import secrets
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import encrypt_secret
from app.core.destinations import DestinationValidationError, validate_resolved_destination
from app.core.templates import build_event_context
from app.core.tenancy import get_owned_project
from app.modules.authentication.models import User
from app.modules.endpoints.config import (
    EndpointConfigError,
    decrypt_runtime_config,
    default_request_config,
    normalize_and_validate_config,
    persistable_config,
    public_config,
    render_request,
    snapshot_config,
)
from app.modules.endpoints.curl import CurlParseError, parse_curl
from app.modules.endpoints.models import EndpointConfigVersion, EndpointStatus, WebhookEndpoint
from app.modules.endpoints.repository import EndpointRepository
from app.modules.endpoints.schemas import (
    CurlParseRequest,
    CurlParseResponse,
    EndpointCreated,
    EndpointCreateRequest,
    EndpointPreviewRequest,
    EndpointRead,
    EndpointSecretRotated,
    EndpointUpdateRequest,
    EndpointValidateRequest,
    PaginatedEndpoints,
    RenderedRequest,
    SampleEvent,
)
from app.modules.events.repository import EventRepository
from app.modules.projects.models import ProjectStatus


def generate_signing_secret() -> str:
    return f"whsec_{secrets.token_urlsafe(32)}"


class EndpointService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.endpoints = EndpointRepository(session)
        self.events = EventRepository(session)

    async def create(self, user: User, payload: EndpointCreateRequest) -> EndpointCreated:
        project = await get_owned_project(self.session, user, payload.project_id)
        if project.status != ProjectStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Archived projects cannot accept new endpoints",
            )
        raw = payload.model_dump()
        defaults = default_request_config(str(payload.url_template or payload.url))
        if payload.headers is None:
            raw["headers"] = defaults["headers"]
        if payload.body_template is None and payload.body_type.value == "json":
            raw["body_template"] = defaults["body_template"]
        config = self._validated_config(raw)
        self._assert_resolvable_host(config["url_template"])
        stored = persistable_config(config)
        secret = generate_signing_secret()
        endpoint = WebhookEndpoint(
            organization_id=project.organization_id,
            project_id=project.id,
            name=payload.name,
            url=stored["url_template"],
            url_template=stored["url_template"],
            description=payload.description.strip() if payload.description else None,
            signing_secret_encrypted=encrypt_secret(secret),
            status=EndpointStatus.ACTIVE,
            subscribed_events=payload.subscribed_events,
            http_method=stored["http_method"],
            query_params=stored["query_params"],
            headers=stored["headers"],
            body_type=stored["body_type"],
            body_template=stored["body_template"],
            auth_type=stored["auth_type"],
            auth_config_encrypted=stored["auth_config_encrypted"],
            timeout_seconds=stored["timeout_seconds"],
            follow_redirects=stored["follow_redirects"],
            config_version=1,
        )
        self.endpoints.add(endpoint)
        await self.session.flush()
        self._add_snapshot(endpoint)
        await self.session.commit()
        await self.session.refresh(endpoint)
        return EndpointCreated(**self._read(endpoint).model_dump(), signing_secret=secret)

    async def list(
        self,
        user: User,
        *,
        page: int,
        page_size: int,
        project_id: UUID | None,
        status_filter: EndpointStatus | None,
    ) -> PaginatedEndpoints:
        if project_id is not None:
            await get_owned_project(self.session, user, project_id)
        items, total = await self.endpoints.list_for_organization(
            user.organization_id,  # type: ignore[arg-type]
            page=page,
            page_size=page_size,
            project_id=project_id,
            status=status_filter,
        )
        return PaginatedEndpoints(
            items=[self._read(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get(self, user: User, endpoint_id: UUID) -> EndpointRead:
        endpoint = await self._owned_endpoint(user, endpoint_id)
        return self._read(endpoint)

    async def update(self, user: User, endpoint_id: UUID, payload: EndpointUpdateRequest) -> EndpointRead:
        endpoint = await self._owned_endpoint(user, endpoint_id)
        data = payload.model_dump(exclude_unset=True)
        if payload.name is not None:
            endpoint.name = payload.name.strip()
        if payload.description is not None:
            endpoint.description = payload.description.strip() or None
        if payload.subscribed_events is not None:
            endpoint.subscribed_events = payload.subscribed_events
        if payload.enabled is not None:
            endpoint.status = EndpointStatus.ACTIVE if payload.enabled else EndpointStatus.DISABLED

        config_fields = {
            "url",
            "url_template",
            "http_method",
            "query_params",
            "headers",
            "body_type",
            "body_template",
            "auth_type",
            "auth_config",
            "timeout_seconds",
            "follow_redirects",
        }
        if config_fields.intersection(data):
            merged = decrypt_runtime_config(endpoint)
            merged.update({key: data[key] for key in config_fields if key in data})
            if payload.http_method is not None:
                merged["http_method"] = payload.http_method.value
            if payload.body_type is not None:
                merged["body_type"] = payload.body_type.value
            if payload.auth_type is not None:
                merged["auth_type"] = payload.auth_type.value
            if payload.query_params is not None:
                merged["query_params"] = [item.model_dump() for item in payload.query_params]
            if payload.headers is not None:
                merged["headers"] = [item.model_dump() for item in payload.headers]
            config = self._validated_config(merged, existing=endpoint)
            self._assert_resolvable_host(config["url_template"])
            stored = persistable_config(config)
            changed = self._config_changed(endpoint, config)
            endpoint.url = stored["url_template"]
            endpoint.url_template = stored["url_template"]
            endpoint.http_method = stored["http_method"]
            endpoint.query_params = stored["query_params"]
            endpoint.headers = stored["headers"]
            endpoint.body_type = stored["body_type"]
            endpoint.body_template = stored["body_template"]
            endpoint.auth_type = stored["auth_type"]
            endpoint.auth_config_encrypted = stored["auth_config_encrypted"]
            endpoint.timeout_seconds = stored["timeout_seconds"]
            endpoint.follow_redirects = stored["follow_redirects"]
            if changed:
                endpoint.config_version += 1
                await self.session.flush()
                self._add_snapshot(endpoint)

        await self.session.commit()
        await self.session.refresh(endpoint)
        return self._read(endpoint)

    async def set_status(self, user: User, endpoint_id: UUID, new_status: EndpointStatus) -> EndpointRead:
        endpoint = await self._owned_endpoint(user, endpoint_id)
        endpoint.status = new_status
        await self.session.commit()
        await self.session.refresh(endpoint)
        return self._read(endpoint)

    async def delete(self, user: User, endpoint_id: UUID) -> None:
        endpoint = await self._owned_endpoint(user, endpoint_id)
        endpoint.deleted_at = datetime.now(UTC)
        endpoint.status = EndpointStatus.DISABLED
        await self.session.commit()

    async def rotate_secret(self, user: User, endpoint_id: UUID) -> EndpointSecretRotated:
        endpoint = await self._owned_endpoint(user, endpoint_id)
        secret = generate_signing_secret()
        endpoint.signing_secret_encrypted = encrypt_secret(secret)
        await self.session.commit()
        return EndpointSecretRotated(id=endpoint.id, signing_secret=secret)

    async def parse_curl(self, user: User, project_id: UUID, payload: CurlParseRequest) -> CurlParseResponse:
        await get_owned_project(self.session, user, project_id)
        try:
            parsed = parse_curl(payload.command)
        except CurlParseError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return CurlParseResponse(
            http_method=parsed.http_method,
            url=parsed.url,
            url_template=parsed.url,
            query_params=parsed.query_params,
            headers=parsed.headers,
            body_type=parsed.body_type,
            body_template=parsed.body_template,
            auth_type=parsed.auth_type,
            auth_config=parsed.auth_config,
            follow_redirects=parsed.follow_redirects,
            warnings=parsed.warnings,
        )

    async def validate_config(self, user: User, project_id: UUID, payload: EndpointValidateRequest) -> dict[str, Any]:
        await get_owned_project(self.session, user, project_id)
        config = self._validated_config(payload.config)
        self._assert_resolvable_host(config["url_template"])
        return {"valid": True}

    async def preview(self, user: User, project_id: UUID, payload: EndpointPreviewRequest) -> RenderedRequest:
        project = await get_owned_project(self.session, user, project_id)
        if payload.endpoint_id is not None:
            endpoint = await self._owned_endpoint(user, payload.endpoint_id)
            if endpoint.project_id != project.id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")
            config = decrypt_runtime_config(endpoint)
        elif payload.config is not None:
            config = self._validated_config(payload.config)
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Preview requires an endpoint or configuration",
            )

        context = await self._preview_context(user, project.id, payload)
        try:
            rendered = render_request(config, context, resolve_dns=True)
        except EndpointConfigError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        rendered.pop("execution_headers", None)
        return RenderedRequest.model_validate(rendered)

    async def _preview_context(self, user: User, project_id: UUID, payload: EndpointPreviewRequest) -> dict[str, Any]:
        if payload.event_id is not None:
            event = await self.events.get_by_id(payload.event_id)
            if event is None or event.organization_id != user.organization_id or event.project_id != project_id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
            return build_event_context(
                event_id=str(event.id),
                event_type=event.event_type,
                timestamp=event.created_at.isoformat(),
                data=event.payload,
            )
        sample = payload.event or SampleEvent(
            data={"order_id": "ORD-1001", "customer": {"name": "John"}, "amount": 500}
        )
        return build_event_context(
            event_id=sample.id,
            event_type=sample.type,
            timestamp=sample.timestamp,
            data=sample.data,
        )

    def _validated_config(self, payload: dict[str, Any], existing: WebhookEndpoint | None = None) -> dict[str, Any]:
        try:
            return normalize_and_validate_config(payload, existing=existing)
        except EndpointConfigError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    def _assert_resolvable_host(self, url_template: str) -> None:
        probe = url_template
        if "{{" in url_template:
            return
        try:
            validate_resolved_destination(probe)
        except DestinationValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    def _config_changed(self, endpoint: WebhookEndpoint, config: dict[str, Any]) -> bool:
        current = decrypt_runtime_config(endpoint)
        comparable_current = {
            "url_template": current["url_template"],
            "http_method": current["http_method"],
            "query_params": current["query_params"],
            "headers": [
                {
                    "enabled": item.get("enabled", True),
                    "key": item.get("key"),
                    "value": item.get("value"),
                    "description": item.get("description") or "",
                    "sensitive": bool(item.get("sensitive")),
                }
                for item in current["headers"]
            ],
            "body_type": current["body_type"],
            "body_template": current["body_template"],
            "auth_type": current["auth_type"],
            "auth_config": current["auth_config"],
            "timeout_seconds": current["timeout_seconds"],
            "follow_redirects": current["follow_redirects"],
        }
        comparable_new = {
            "url_template": config["url_template"],
            "http_method": config["http_method"],
            "query_params": config["query_params"],
            "headers": config["headers"],
            "body_type": config["body_type"],
            "body_template": config["body_template"],
            "auth_type": config["auth_type"],
            "auth_config": config["auth_config"],
            "timeout_seconds": config["timeout_seconds"],
            "follow_redirects": config["follow_redirects"],
        }
        return comparable_current != comparable_new

    def _add_snapshot(self, endpoint: WebhookEndpoint) -> None:
        self.session.add(
            EndpointConfigVersion(
                endpoint_id=endpoint.id,
                organization_id=endpoint.organization_id,
                project_id=endpoint.project_id,
                version=endpoint.config_version,
                config=snapshot_config(endpoint),
            )
        )

    def _read(self, endpoint: WebhookEndpoint) -> EndpointRead:
        public = public_config(endpoint)
        return EndpointRead(
            id=endpoint.id,
            organization_id=endpoint.organization_id,
            project_id=endpoint.project_id,
            name=endpoint.name,
            url=public["url"],
            url_template=public["url_template"],
            description=endpoint.description,
            status=endpoint.status,
            subscribed_events=endpoint.subscribed_events,
            http_method=public["http_method"],
            query_params=public["query_params"],
            headers=public["headers"],
            body_type=public["body_type"],
            body_template=public["body_template"],
            auth_type=public["auth_type"],
            auth_config=public["auth_config"],
            timeout_seconds=public["timeout_seconds"],
            follow_redirects=public["follow_redirects"],
            config_version=public["config_version"],
            created_at=endpoint.created_at,
            updated_at=endpoint.updated_at,
        )

    async def _owned_endpoint(self, user: User, endpoint_id: UUID) -> WebhookEndpoint:
        endpoint = await self.endpoints.get_by_id(endpoint_id)
        if (
            endpoint is None
            or endpoint.deleted_at is not None
            or endpoint.organization_id != user.organization_id
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")
        return endpoint
