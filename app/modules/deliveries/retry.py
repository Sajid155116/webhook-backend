import random
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

DEFAULT_RETRY_POLICY = {
    "max_attempts": 5,
    "initial_delay_seconds": 5,
    "multiplier": 2,
    "max_delay_seconds": 900,
    "jitter_ratio": 0.2,
    "retryable_status_codes": [408, 425, 429, 500, 502, 503, 504],
}

PERMANENT_STATUS_CODES = {400, 401, 403, 404, 422}


def normalize_retry_policy(value: dict[str, Any] | None) -> dict[str, Any]:
    policy = dict(DEFAULT_RETRY_POLICY)
    if value:
        policy.update({key: value[key] for key in DEFAULT_RETRY_POLICY if key in value})
    policy["max_attempts"] = max(1, min(int(policy["max_attempts"]), 10))
    policy["initial_delay_seconds"] = max(1, int(policy["initial_delay_seconds"]))
    policy["multiplier"] = max(1, float(policy["multiplier"]))
    policy["max_delay_seconds"] = max(policy["initial_delay_seconds"], int(policy["max_delay_seconds"]))
    policy["jitter_ratio"] = min(0.5, max(0.0, float(policy["jitter_ratio"])))
    policy["retryable_status_codes"] = [int(code) for code in policy["retryable_status_codes"]]
    return policy


def classify_http_status(status_code: int, policy: dict[str, Any]) -> str:
    if 200 <= status_code <= 299:
        return "succeeded"
    if status_code in PERMANENT_STATUS_CODES:
        return "permanent_failure"
    if status_code in set(policy["retryable_status_codes"]):
        return "retryable_failure"
    if 400 <= status_code <= 499:
        return "permanent_failure"
    return "retryable_failure"


def classify_transport_error(error_type: str) -> str:
    if error_type in {"read_timeout", "remote_protocol_error"}:
        return "unknown"
    return "retryable_failure"


def next_retry_at(
    *,
    attempt_count: int,
    policy: dict[str, Any],
    retry_after: str | None = None,
    now: datetime | None = None,
) -> datetime:
    current = now or datetime.now(UTC)
    if retry_after:
        parsed = _parse_retry_after(retry_after, current)
        if parsed is not None:
            return parsed
    delay = policy["initial_delay_seconds"] * (policy["multiplier"] ** max(0, attempt_count - 1))
    delay = min(delay, policy["max_delay_seconds"])
    jitter = delay * policy["jitter_ratio"]
    delay = max(1, delay + random.uniform(-jitter, jitter))
    return current + timedelta(seconds=delay)


def _parse_retry_after(value: str, now: datetime) -> datetime | None:
    cleaned = value.strip()
    if cleaned.isdigit():
        return now + timedelta(seconds=min(int(cleaned), 900))
    try:
        parsed = parsedate_to_datetime(cleaned)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed
