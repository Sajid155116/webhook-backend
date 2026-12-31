import json
import re
from typing import Any
from urllib.parse import urlencode, urlparse, urlunparse

from app.core.config import get_settings
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.destinations import DestinationValidationError, validate_resolved_destination, validate_url_template
from app.core.templates import TemplateRenderError, render_json, render_string
from app.modules.endpoints.models import AuthType, BodyType, HttpMethod, WebhookEndpoint

HEADER_NAME_PATTERN = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
RESERVED_HEADERS = {
    "host",
    "content-length",
    "connection",
    "transfer-encoding",
    "user-agent",
    "x-webhook-signature",
    "x-webhook-id",
    "x-webhook-timestamp",
    "x-webhook-event",
    "x-delivery-id",
    "webhook-id",
    "webhook-timestamp",
    "webhook-signature",
    "x-integration-delivery-id",
    "x-integration-event-id",
    "x-integration-attempt",
    "x-integration-signature",
    "x-integration-timestamp",
    "idempotency-key",
}
MASK = "********"
DEFAULT_BODY = {
    "id": "{{event.id}}",
    "type": "{{event.type}}",
    "timestamp": "{{event.timestamp}}",
    "data": "{{event.data}}",
}


class EndpointConfigError(ValueError):
    pass


def default_request_config(url: str) -> dict[str, Any]:
    return {
        "url_template": url,
        "http_method": HttpMethod.POST.value,
        "query_params": [],
        "headers": [
            {
                "enabled": True,
                "key": "Content-Type",
                "value": "application/json",
                "description": "",
                "sensitive": False,
            }
        ],
        "body_type": BodyType.JSON.value,
        "body_template": DEFAULT_BODY,
        "auth_type": AuthType.NONE.value,
        "auth_config": {},
        "timeout_seconds": get_settings().endpoint_timeout_default,
        "follow_redirects": False,
    }


def normalize_and_validate_config(payload: dict[str, Any], existing: WebhookEndpoint | None = None) -> dict[str, Any]:
    settings = get_settings()
    fallback_url = existing.url_template if existing else ""
    url_template = str(payload.get("url_template") or payload.get("url") or fallback_url).strip()
    try:
        url_template = validate_url_template(url_template)
    except DestinationValidationError as exc:
        raise EndpointConfigError(str(exc)) from exc

    method = str(payload.get("http_method") or (existing.http_method if existing else HttpMethod.POST.value)).upper()
    if method not in {item.value for item in HttpMethod}:
        raise EndpointConfigError("HTTP method must be GET, POST, PUT, PATCH or DELETE")

    existing_params = existing.query_params if existing else []
    query_params = _normalize_pairs(payload.get("query_params"), existing_params, kind="query")
    headers = _normalize_headers(payload.get("headers"), existing.headers if existing else [])
    body_type = str(payload.get("body_type") or (existing.body_type if existing else BodyType.JSON.value))
    if body_type not in {item.value for item in BodyType}:
        raise EndpointConfigError("Body type must be none, json, raw or form")
    if "body_template" in payload:
        body_template = payload.get("body_template")
    else:
        body_template = existing.body_template if existing else DEFAULT_BODY
    body_template = _normalize_body(body_type, body_template)

    auth_type = str(payload.get("auth_type") or (existing.auth_type if existing else AuthType.NONE.value))
    if auth_type not in {item.value for item in AuthType}:
        raise EndpointConfigError("Unsupported authentication type")
    incoming_auth = payload.get("auth_config") if "auth_config" in payload else None
    auth_config = _normalize_auth(auth_type, incoming_auth, existing)

    timeout = payload.get("timeout_seconds")
    if timeout is None:
        timeout = existing.timeout_seconds if existing else settings.endpoint_timeout_default
    timeout = int(timeout)
    if timeout < 1 or timeout > settings.endpoint_timeout_max:
        raise EndpointConfigError(f"Timeout must be between 1 and {settings.endpoint_timeout_max} seconds")

    follow_redirects = payload.get("follow_redirects")
    if follow_redirects is None:
        follow_redirects = existing.follow_redirects if existing else False

    encoded = json.dumps(
        {
            "url_template": url_template,
            "query_params": query_params,
            "headers": headers,
            "body_template": body_template,
            "auth_config": auth_config,
        },
        default=str,
    )
    if len(encoded.encode("utf-8")) > settings.endpoint_config_max_bytes:
        raise EndpointConfigError("Endpoint configuration is too large")

    return {
        "url_template": url_template,
        "http_method": method,
        "query_params": query_params,
        "headers": headers,
        "body_type": body_type,
        "body_template": body_template,
        "auth_type": auth_type,
        "auth_config": auth_config,
        "timeout_seconds": timeout,
        "follow_redirects": bool(follow_redirects),
    }


def persistable_config(config: dict[str, Any]) -> dict[str, Any]:
    stored_headers = []
    for header in config["headers"]:
        item = {
            "enabled": header["enabled"],
            "key": header["key"],
            "description": header.get("description") or "",
            "sensitive": bool(header.get("sensitive")),
        }
        if item["sensitive"]:
            if header.get("value"):
                item["value_encrypted"] = encrypt_secret(header["value"])
            else:
                item["value_encrypted"] = header.get("value_encrypted")
        else:
            item["value"] = header.get("value") or ""
        stored_headers.append(item)

    auth_encrypted = None
    if config["auth_type"] != AuthType.NONE.value:
        auth_encrypted = encrypt_secret(json.dumps(config["auth_config"]))

    return {
        **config,
        "headers": stored_headers,
        "auth_config_encrypted": auth_encrypted,
    }


def public_config(endpoint: WebhookEndpoint) -> dict[str, Any]:
    headers = []
    for header in endpoint.headers or []:
        sensitive = bool(header.get("sensitive"))
        headers.append(
            {
                "enabled": bool(header.get("enabled", True)),
                "key": header.get("key") or "",
                "value": (
                    MASK
                    if sensitive and (header.get("value_encrypted") or header.get("value"))
                    else header.get("value") or ""
                ),
                "description": header.get("description") or "",
                "sensitive": sensitive,
                "configured": bool(header.get("value_encrypted") or header.get("value")),
            }
        )
    auth_config = _public_auth(endpoint)
    return {
        "url": endpoint.url_template,
        "url_template": endpoint.url_template,
        "http_method": endpoint.http_method,
        "query_params": endpoint.query_params or [],
        "headers": headers,
        "body_type": endpoint.body_type,
        "body_template": endpoint.body_template,
        "auth_type": endpoint.auth_type,
        "auth_config": auth_config,
        "timeout_seconds": endpoint.timeout_seconds,
        "follow_redirects": endpoint.follow_redirects,
        "config_version": endpoint.config_version,
    }


def snapshot_config(endpoint: WebhookEndpoint) -> dict[str, Any]:
    return {
        "url_template": endpoint.url_template,
        "http_method": endpoint.http_method,
        "query_params": endpoint.query_params,
        "headers": endpoint.headers,
        "body_type": endpoint.body_type,
        "body_template": endpoint.body_template,
        "auth_type": endpoint.auth_type,
        "auth_config_encrypted": endpoint.auth_config_encrypted,
        "timeout_seconds": endpoint.timeout_seconds,
        "follow_redirects": endpoint.follow_redirects,
        "retry_policy": endpoint.retry_policy,
        "status": endpoint.status.value,
        "subscribed_events": endpoint.subscribed_events,
        "config_version": endpoint.config_version,
    }


def decrypt_runtime_config(endpoint: WebhookEndpoint) -> dict[str, Any]:
    headers = []
    for header in endpoint.headers or []:
        value = header.get("value") or ""
        if header.get("sensitive") and header.get("value_encrypted"):
            value = decrypt_secret(header["value_encrypted"])
        headers.append({**header, "value": value})
    auth_config = {}
    if endpoint.auth_config_encrypted:
        auth_config = json.loads(decrypt_secret(endpoint.auth_config_encrypted))
    return {
        "url_template": endpoint.url_template,
        "http_method": endpoint.http_method,
        "query_params": endpoint.query_params or [],
        "headers": headers,
        "body_type": endpoint.body_type,
        "body_template": endpoint.body_template,
        "auth_type": endpoint.auth_type,
        "auth_config": auth_config,
        "timeout_seconds": endpoint.timeout_seconds,
        "follow_redirects": endpoint.follow_redirects,
    }


def render_request(config: dict[str, Any], context: dict[str, Any], *, resolve_dns: bool = True) -> dict[str, Any]:
    try:
        url = render_string(config["url_template"], context)
        query_pairs: list[tuple[str, str]] = []
        rendered_params = []
        for param in config.get("query_params") or []:
            if not param.get("enabled", True):
                continue
            key = str(param.get("key") or "")
            value = render_string(str(param.get("value") or ""), context)
            query_pairs.append((key, value))
            rendered_params.append({"key": key, "value": value})

        headers: dict[str, str] = {}
        public_headers = []
        for header in config.get("headers") or []:
            if not header.get("enabled", True):
                continue
            key = str(header.get("key") or "")
            value = render_string(str(header.get("value") or ""), context)
            headers[key] = value
            public_headers.append(
                {
                    "key": key,
                    "value": MASK if header.get("sensitive") else value,
                    "sensitive": bool(header.get("sensitive")),
                }
            )

        auth_type = config.get("auth_type") or AuthType.NONE.value
        auth_config = config.get("auth_config") or {}
        if auth_type == AuthType.BEARER.value:
            headers["Authorization"] = f"Bearer {auth_config.get('token', '')}"
            public_headers.append({"key": "Authorization", "value": MASK, "sensitive": True})
        elif auth_type == AuthType.BASIC.value:
            import base64

            token = base64.b64encode(
                f"{auth_config.get('username', '')}:{auth_config.get('password', '')}".encode()
            ).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
            public_headers.append({"key": "Authorization", "value": MASK, "sensitive": True})
        elif auth_type == AuthType.API_KEY_HEADER.value:
            header_name = auth_config.get("header_name") or "X-API-Key"
            headers[header_name] = auth_config.get("api_key") or ""
            public_headers.append({"key": header_name, "value": MASK, "sensitive": True})
        elif auth_type == AuthType.API_KEY_QUERY.value:
            param_name = auth_config.get("param_name") or "api_key"
            query_pairs.append((param_name, auth_config.get("api_key") or ""))
            rendered_params.append({"key": param_name, "value": MASK})

        body = None
        content_type = headers.get("Content-Type") or headers.get("content-type")
        body_type = config.get("body_type") or BodyType.NONE.value
        if body_type == BodyType.JSON.value:
            body = render_json(config.get("body_template"), context)
            content_type = content_type or "application/json"
        elif body_type == BodyType.RAW.value:
            body = render_string(str(config.get("body_template") or ""), context)
            content_type = content_type or "text/plain"
        elif body_type == BodyType.FORM.value:
            form_values = config.get("body_template") or {}
            if isinstance(form_values, str):
                body = render_string(form_values, context)
            else:
                rendered_form = {key: render_string(str(value), context) for key, value in dict(form_values).items()}
                body = urlencode(rendered_form)
            content_type = content_type or "application/x-www-form-urlencoded"

        parsed = urlparse(url)
        final_url = urlunparse(
            (
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                parsed.params,
                urlencode(query_pairs),
                parsed.fragment,
            )
        )
        if resolve_dns:
            validate_resolved_destination(final_url)
        else:
            validate_url_template(final_url)
    except (TemplateRenderError, DestinationValidationError) as exc:
        raise EndpointConfigError(str(exc)) from exc

    return {
        "http_method": config["http_method"],
        "url": final_url,
        "query_params": rendered_params,
        "headers": public_headers,
        "execution_headers": headers,
        "body": body,
        "content_type": content_type,
        "timeout_seconds": config["timeout_seconds"],
        "follow_redirects": config["follow_redirects"],
    }


def _normalize_pairs(value: Any, existing: list[dict], *, kind: str) -> list[dict[str, Any]]:
    items = existing if value is None else value
    if not isinstance(items, list):
        raise EndpointConfigError(f"{kind} parameters must be a list")
    if len(items) > get_settings().endpoint_max_headers:
        raise EndpointConfigError(f"Too many {kind} parameters")
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            raise EndpointConfigError(f"Invalid {kind} parameter")
        key = str(item.get("key") or "").strip()
        if not key:
            continue
        if kind == "query" and ("\r" in key or "\n" in key):
            raise EndpointConfigError("Query parameter names cannot contain CR or LF")
        normalized.append(
            {
                "enabled": bool(item.get("enabled", True)),
                "key": key,
                "value": str(item.get("value") or ""),
                "description": str(item.get("description") or ""),
            }
        )
    return normalized


def _normalize_headers(value: Any, existing: list[dict]) -> list[dict[str, Any]]:
    items = existing if value is None else value
    if not isinstance(items, list):
        raise EndpointConfigError("Headers must be a list")
    settings = get_settings()
    if len(items) > settings.endpoint_max_headers:
        raise EndpointConfigError("Too many headers")
    existing_by_key = {str(item.get("key") or "").lower(): item for item in existing}
    normalized = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise EndpointConfigError("Invalid header")
        key = str(item.get("key") or "").strip()
        if not key:
            continue
        if not HEADER_NAME_PATTERN.fullmatch(key):
            raise EndpointConfigError(f"Invalid header name: {key}")
        if key.lower() in RESERVED_HEADERS:
            raise EndpointConfigError(f"Header '{key}' is managed by the platform")
        if key.lower() in seen:
            raise EndpointConfigError(f"Duplicate header: {key}")
        seen.add(key.lower())
        sensitive = bool(item.get("sensitive")) or key.lower() in {"authorization", "x-api-key", "cookie"}
        raw_value = item.get("value")
        previous = existing_by_key.get(key.lower())
        if sensitive and (raw_value in {None, "", MASK}) and previous:
            value_encrypted = previous.get("value_encrypted")
            plaintext = previous.get("value") or ""
            if value_encrypted:
                plaintext = decrypt_secret(value_encrypted)
            normalized.append(
                {
                    "enabled": bool(item.get("enabled", True)),
                    "key": key,
                    "value": plaintext,
                    "description": str(item.get("description") or ""),
                    "sensitive": True,
                }
            )
            continue
        header_value = "" if raw_value is None else str(raw_value)
        if "\r" in header_value or "\n" in header_value or "\r" in key or "\n" in key:
            raise EndpointConfigError("Header names and values cannot contain CR or LF")
        if len(header_value) > settings.endpoint_max_header_value_length:
            raise EndpointConfigError(f"Header '{key}' is too long")
        normalized.append(
            {
                "enabled": bool(item.get("enabled", True)),
                "key": key,
                "value": header_value,
                "description": str(item.get("description") or ""),
                "sensitive": sensitive,
            }
        )
    return normalized


def _normalize_body(body_type: str, body_template: Any) -> Any:
    if body_type == BodyType.NONE.value:
        return None
    if body_type == BodyType.JSON.value:
        if isinstance(body_template, str):
            try:
                body_template = json.loads(body_template)
            except json.JSONDecodeError as exc:
                raise EndpointConfigError(f"JSON body is invalid: {exc.msg}") from exc
        if not isinstance(body_template, (dict, list)):
            raise EndpointConfigError("JSON body must be an object or array")
        return body_template
    if body_type == BodyType.RAW.value:
        if body_template is None:
            return ""
        if not isinstance(body_template, str):
            raise EndpointConfigError("Raw body must be text")
        return body_template
    if isinstance(body_template, str):
        return body_template
    if isinstance(body_template, dict):
        return {str(key): str(value) for key, value in body_template.items()}
    raise EndpointConfigError("Form body must be an object or encoded string")


def _normalize_auth(
    auth_type: str,
    incoming: dict[str, Any] | None,
    existing: WebhookEndpoint | None,
) -> dict[str, Any]:
    previous = {}
    if existing and existing.auth_config_encrypted:
        previous = json.loads(decrypt_secret(existing.auth_config_encrypted))
    incoming = incoming or {}
    if auth_type == AuthType.NONE.value:
        return {}
    if auth_type == AuthType.BEARER.value:
        token = str(incoming.get("token") or "")
        if token in {"", MASK}:
            token = previous.get("token") or ""
        if not token:
            raise EndpointConfigError("Bearer token is required")
        return {"token": token}
    if auth_type == AuthType.BASIC.value:
        username = str(incoming.get("username") or previous.get("username") or "")
        password = str(incoming.get("password") or "")
        if password in {"", MASK}:
            password = previous.get("password") or ""
        if not username or not password:
            raise EndpointConfigError("Basic authentication requires a username and password")
        return {"username": username, "password": password}
    if auth_type == AuthType.API_KEY_HEADER.value:
        header_name = str(incoming.get("header_name") or previous.get("header_name") or "X-API-Key")
        api_key = str(incoming.get("api_key") or "")
        if api_key in {"", MASK}:
            api_key = previous.get("api_key") or ""
        if not HEADER_NAME_PATTERN.fullmatch(header_name):
            raise EndpointConfigError("API key header name is invalid")
        if header_name.lower() in RESERVED_HEADERS:
            raise EndpointConfigError(f"Header '{header_name}' is managed by the platform")
        if not api_key:
            raise EndpointConfigError("API key is required")
        return {"header_name": header_name, "api_key": api_key}
    param_name = str(incoming.get("param_name") or previous.get("param_name") or "api_key")
    api_key = str(incoming.get("api_key") or "")
    if api_key in {"", MASK}:
        api_key = previous.get("api_key") or ""
    if not param_name or not api_key:
        raise EndpointConfigError("API key query authentication requires a parameter name and key")
    return {"param_name": param_name, "api_key": api_key}


def _public_auth(endpoint: WebhookEndpoint) -> dict[str, Any]:
    if endpoint.auth_type == AuthType.NONE.value or not endpoint.auth_config_encrypted:
        return {}
    stored = json.loads(decrypt_secret(endpoint.auth_config_encrypted))
    if endpoint.auth_type == AuthType.BEARER.value:
        return {"token": MASK, "token_configured": True}
    if endpoint.auth_type == AuthType.BASIC.value:
        return {"username": stored.get("username") or "", "password": MASK, "password_configured": True}
    if endpoint.auth_type == AuthType.API_KEY_HEADER.value:
        return {
            "header_name": stored.get("header_name") or "X-API-Key",
            "api_key": MASK,
            "api_key_configured": True,
        }
    return {
        "param_name": stored.get("param_name") or "api_key",
        "api_key": MASK,
        "api_key_configured": True,
    }
