import json
import logging
import socket
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.core.destinations import DestinationValidationError
from app.core.http_client import execute_http_request
from app.core.templates import TemplateRenderError, build_event_context
from app.database.session import AsyncSessionLocal
from app.modules.deliveries.dispatch import refresh_event_status
from app.modules.deliveries.models import AttemptOutcome, Delivery, DeliveryAttempt, DeliveryAuditLog, DeliveryStatus
from app.modules.deliveries.redact import redact_headers, truncate_text
from app.modules.deliveries.retry import classify_http_status, classify_transport_error, next_retry_at
from app.modules.deliveries.signing import sign_payload
from app.modules.endpoints.config import EndpointConfigError, render_request
from app.modules.endpoints.models import AuthType
from app.modules.events.models import Event

logger = logging.getLogger(__name__)
TERMINAL_STATUSES = {
    DeliveryStatus.SUCCEEDED,
    DeliveryStatus.FAILED,
    DeliveryStatus.CANCELLED,
}


class DeliveryWorker:
    async def run(self, delivery_id: UUID) -> None:
        owner = f"{socket.gethostname()}:{uuid4()}"
        async with AsyncSessionLocal() as session:
            delivery = await self._claim(session, delivery_id, owner)
            if delivery is None:
                await session.commit()
                return
            await session.commit()

        async with AsyncSessionLocal() as session:
            delivery = await session.get(Delivery, delivery_id)
            if delivery is None or delivery.lease_owner != owner:
                return
            try:
                await self._execute(session, delivery)
                await session.commit()
            except Exception:
                await session.rollback()
                logger.exception(
                    "Delivery execution crashed",
                    extra={"delivery_id": str(delivery_id)},
                )
                raise

    async def _claim(self, session: AsyncSession, delivery_id: UUID, owner: str) -> Delivery | None:
        now = datetime.now(UTC)
        lease_until = now + timedelta(seconds=get_settings().delivery_lease_seconds)
        result = await session.execute(
            update(Delivery)
            .where(
                Delivery.id == delivery_id,
                or_(
                    Delivery.status.in_(
                        [DeliveryStatus.PENDING, DeliveryStatus.QUEUED, DeliveryStatus.RETRY_SCHEDULED]
                    ),
                    (Delivery.status == DeliveryStatus.PROCESSING) & (Delivery.lease_expires_at < now),
                ),
            )
            .values(
                status=DeliveryStatus.PROCESSING,
                lease_owner=owner,
                lease_expires_at=lease_until,
                started_at=Delivery.started_at,
            )
            .returning(Delivery.id)
        )
        claimed_id = result.scalar_one_or_none()
        if claimed_id is None:
            existing = await session.get(Delivery, delivery_id)
            if existing and existing.status in TERMINAL_STATUSES:
                logger.info("Skipping completed delivery %s", delivery_id)
            return None
        delivery = await session.get(Delivery, delivery_id)
        if delivery and delivery.started_at is None:
            delivery.started_at = now
        if delivery:
            session.add(
                DeliveryAuditLog(
                    delivery_id=delivery.id,
                    event_id=delivery.event_id,
                    organization_id=delivery.organization_id,
                    project_id=delivery.project_id,
                    actor=owner,
                    action="delivery.claimed",
                    previous_state=DeliveryStatus.QUEUED.value,
                    new_state=DeliveryStatus.PROCESSING.value,
                    reason="Worker claimed delivery",
                    metadata_json={},
                )
            )
        return delivery

    async def _execute(self, session: AsyncSession, delivery: Delivery) -> None:
        event = await session.get(Event, delivery.event_id)
        if event is None:
            await self._fail(session, delivery, "event_missing", "Event no longer exists", permanent=True)
            return

        attempt_number = delivery.attempt_count + 1
        started = datetime.now(UTC)
        snapshot = dict(delivery.request_snapshot)
        runtime = _runtime_from_snapshot(snapshot)
        context = build_event_context(
            event_id=str(event.id),
            event_type=event.event_type,
            timestamp=event.created_at.isoformat(),
            data=event.payload,
            delivery_id=str(delivery.id),
            attempt_number=attempt_number,
        )
        try:
            rendered = render_request(runtime, context, resolve_dns=True)
            body_bytes = _encode_body(rendered)
            timestamp = str(int(started.timestamp()))
            secret = decrypt_secret(snapshot["signing_secret_encrypted"])
            headers = _execution_headers(rendered, delivery, event, attempt_number, timestamp, secret, body_bytes)
        except (EndpointConfigError, TemplateRenderError, DestinationValidationError, KeyError, ValueError) as exc:
            await self._record_attempt(
                session,
                delivery,
                attempt_number=attempt_number,
                started=started,
                method=snapshot.get("http_method") or "POST",
                url=snapshot.get("url_template") or "",
                request_headers={},
                request_body=None,
                result_status=None,
                response_headers=None,
                response_body=None,
                error_type="configuration_error",
                error_message=str(exc),
                outcome=AttemptOutcome.PERMANENT_FAILURE,
            )
            await self._fail(session, delivery, "configuration_error", str(exc), permanent=True)
            return

        result = execute_http_request(
            method=rendered["http_method"],
            url=rendered["url"],
            headers=headers,
            body=body_bytes,
            timeout_seconds=rendered["timeout_seconds"],
            follow_redirects=bool(rendered["follow_redirects"]),
        )
        completed = datetime.now(UTC)
        duration_ms = int((completed - started).total_seconds() * 1000)
        policy = delivery.retry_policy
        retry_after = None
        if result.status_code is not None:
            classification = classify_http_status(result.status_code, policy)
            retry_after = result.headers.get("retry-after") or result.headers.get("Retry-After")
            error_type = None if classification == "succeeded" else f"http_{result.status_code}"
            error_message = None if classification == "succeeded" else f"Destination returned HTTP {result.status_code}"
        else:
            classification = classify_transport_error(result.error_type or "connection_error")
            error_type = result.error_type
            error_message = result.error_message

        outcome = {
            "succeeded": AttemptOutcome.SUCCEEDED,
            "retryable_failure": AttemptOutcome.RETRYABLE_FAILURE,
            "permanent_failure": AttemptOutcome.PERMANENT_FAILURE,
            "unknown": AttemptOutcome.UNKNOWN,
        }[classification]
        await self._record_attempt(
            session,
            delivery,
            attempt_number=attempt_number,
            started=started,
            completed=completed,
            duration_ms=duration_ms,
            method=rendered["http_method"],
            url=rendered["url"],
            request_headers=redact_headers(headers),
            request_body=truncate_text(
                body_bytes.decode("utf-8", errors="replace") if body_bytes else None,
                get_settings().delivery_request_max_bytes,
            ),
            result_status=result.status_code,
            response_headers=redact_headers(result.headers),
            response_body=truncate_text(result.body, get_settings().delivery_response_max_bytes),
            error_type=error_type,
            error_message=error_message,
            outcome=outcome,
        )
        delivery.attempt_count = attempt_number
        delivery.last_attempt_at = completed
        delivery.last_http_status = result.status_code
        delivery.last_error_code = error_type
        delivery.last_error_message = error_message
        delivery.lease_owner = None
        delivery.lease_expires_at = None

        if classification == "succeeded":
            delivery.status = DeliveryStatus.SUCCEEDED
            delivery.completed_at = completed
            delivery.next_retry_at = None
            action = "delivery.succeeded"
        elif classification == "unknown":
            delivery.status = DeliveryStatus.UNKNOWN
            delivery.completed_at = completed
            delivery.next_retry_at = None
            action = "delivery.unknown"
        elif classification == "permanent_failure" or attempt_number >= delivery.max_attempts:
            delivery.status = DeliveryStatus.FAILED
            delivery.completed_at = completed
            delivery.next_retry_at = None
            action = "delivery.failed"
        else:
            delivery.status = DeliveryStatus.RETRY_SCHEDULED
            delivery.next_retry_at = next_retry_at(
                attempt_count=attempt_number,
                policy=policy,
                retry_after=retry_after,
            )
            action = "delivery.retry_scheduled"

        session.add(
            DeliveryAuditLog(
                delivery_id=delivery.id,
                event_id=delivery.event_id,
                organization_id=delivery.organization_id,
                project_id=delivery.project_id,
                actor="worker",
                action=action,
                previous_state=DeliveryStatus.PROCESSING.value,
                new_state=delivery.status.value,
                reason=error_message,
                metadata_json={"attempt_number": attempt_number, "http_status": result.status_code},
            )
        )
        await refresh_event_status(session, delivery.event_id)
        logger.info(
            "Delivery attempt finished event_id=%s delivery_id=%s endpoint_id=%s attempt=%s status=%s",
            delivery.event_id,
            delivery.id,
            delivery.endpoint_id,
            attempt_number,
            delivery.status.value,
        )

    async def _record_attempt(self, session: AsyncSession, delivery: Delivery, **kwargs) -> None:
        session.add(
            DeliveryAttempt(
                delivery_id=delivery.id,
                attempt_number=kwargs["attempt_number"],
                started_at=kwargs["started"],
                completed_at=kwargs.get("completed") or datetime.now(UTC),
                duration_ms=kwargs.get("duration_ms"),
                http_method=kwargs["method"],
                resolved_url=kwargs["url"][:2048],
                request_headers=kwargs["request_headers"],
                request_body=kwargs["request_body"],
                response_status_code=kwargs["result_status"],
                response_headers=kwargs["response_headers"],
                response_body=kwargs["response_body"],
                error_type=kwargs["error_type"],
                error_message=kwargs["error_message"],
                outcome=kwargs["outcome"],
            )
        )

    async def _fail(
        self,
        session: AsyncSession,
        delivery: Delivery,
        code: str,
        message: str,
        *,
        permanent: bool,
    ) -> None:
        delivery.status = DeliveryStatus.FAILED if permanent else DeliveryStatus.RETRY_SCHEDULED
        delivery.last_error_code = code
        delivery.last_error_message = message
        delivery.completed_at = datetime.now(UTC)
        delivery.lease_owner = None
        delivery.lease_expires_at = None
        await refresh_event_status(session, delivery.event_id)


def _runtime_from_snapshot(snapshot: dict) -> dict:
    headers = []
    for header in snapshot.get("headers") or []:
        value = header.get("value") or ""
        if header.get("sensitive") and header.get("value_encrypted"):
            value = decrypt_secret(header["value_encrypted"])
        headers.append({**header, "value": value})
    auth_config = {}
    if snapshot.get("auth_config_encrypted"):
        auth_config = json.loads(decrypt_secret(snapshot["auth_config_encrypted"]))
    return {
        "url_template": snapshot["url_template"],
        "http_method": snapshot["http_method"],
        "query_params": snapshot.get("query_params") or [],
        "headers": headers,
        "body_type": snapshot["body_type"],
        "body_template": snapshot.get("body_template"),
        "auth_type": snapshot.get("auth_type") or AuthType.NONE.value,
        "auth_config": auth_config,
        "timeout_seconds": snapshot.get("timeout_seconds") or 10,
        "follow_redirects": bool(snapshot.get("follow_redirects")),
    }


def _encode_body(rendered: dict) -> bytes | None:
    body = rendered.get("body")
    if body is None:
        return None
    if isinstance(body, (dict, list)):
        return json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return str(body).encode("utf-8")


def _execution_headers(
    rendered: dict,
    delivery: Delivery,
    event: Event,
    attempt_number: int,
    timestamp: str,
    secret: str,
    body: bytes | None,
) -> dict[str, str]:
    headers = dict(rendered.get("execution_headers") or {})
    header_names = {key.lower() for key in headers}
    if rendered.get("content_type") and "content-type" not in header_names:
        headers["Content-Type"] = rendered["content_type"]
    headers["User-Agent"] = "WebhookPlatform/1.0"
    headers["X-Integration-Delivery-ID"] = str(delivery.id)
    headers["X-Integration-Event-ID"] = str(event.id)
    headers["X-Integration-Attempt"] = str(attempt_number)
    headers["X-Integration-Timestamp"] = timestamp
    headers["Idempotency-Key"] = delivery.idempotency_key or str(delivery.id)
    headers["X-Integration-Signature"] = sign_payload(
        secret=secret,
        timestamp=timestamp,
        delivery_id=str(delivery.id),
        body=body or b"",
    )
    return headers
