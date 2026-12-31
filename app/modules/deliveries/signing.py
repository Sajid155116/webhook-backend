import hashlib
import hmac
import time

SIGNATURE_TOLERANCE_SECONDS = 300


def sign_payload(*, secret: str, timestamp: str, delivery_id: str, body: bytes) -> str:
    message = f"{timestamp}.{delivery_id}.".encode() + body
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"v1={digest}"


def verify_signature(
    *,
    secret: str,
    timestamp: str,
    delivery_id: str,
    body: bytes,
    signature: str,
    now: int | None = None,
) -> bool:
    try:
        issued_at = int(timestamp)
    except ValueError:
        return False
    current = now if now is not None else int(time.time())
    if abs(current - issued_at) > SIGNATURE_TOLERANCE_SECONDS:
        return False
    expected = sign_payload(secret=secret, timestamp=timestamp, delivery_id=delivery_id, body=body)
    return hmac.compare_digest(expected, signature)
