# Delivery request signing

Each outbound delivery is signed with the endpoint signing secret (`whsec_...`).

## Headers

| Header | Meaning |
|---|---|
| `X-Integration-Delivery-ID` | Stable delivery identifier. Also used as the destination idempotency key. |
| `X-Integration-Event-ID` | Source event identifier. |
| `X-Integration-Attempt` | Attempt number, starting at 1. |
| `X-Integration-Timestamp` | Unix timestamp in seconds when this attempt was signed. |
| `X-Integration-Signature` | `v1=<hex hmac sha256>` |
| `Idempotency-Key` | Same value as the delivery ID. It stays constant across retries. |
| `User-Agent` | `WebhookPlatform/1.0` |

## Signature payload

```text
HMAC_SHA256(secret, "{timestamp}.{delivery_id}." + raw_request_body)
```

The timestamp and delivery ID are included so receivers can reject replayed requests. The raw body is the exact bytes sent on the wire. Retries keep the same delivery ID and body for the same event and configuration snapshot. The timestamp and attempt header change on each attempt, so the signature value also changes.

## Verification

1. Read `X-Integration-Timestamp`, `X-Integration-Delivery-ID`, and `X-Integration-Signature`.
2. Reject the request if the timestamp is more than 300 seconds from the receiver clock.
3. Recompute `v1=` plus the hex HMAC of `{timestamp}.{delivery_id}.` concatenated with the raw body.
4. Compare signatures with a constant-time check.
5. Treat `Idempotency-Key` / delivery ID as the duplicate-prevention key. The platform provides at-least-once delivery, not exactly-once execution.

The signing secret is shown only when the endpoint is created or rotated. It is never returned by later GET APIs.
