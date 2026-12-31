from dataclasses import dataclass
from urllib.parse import urlparse, urlunparse

import httpx

from app.core.config import get_settings
from app.core.destinations import DestinationValidationError, resolve_destination


@dataclass
class HttpExecutionResult:
    status_code: int | None
    headers: dict[str, str]
    body: str | None
    error_type: str | None = None
    error_message: str | None = None
    transmitted: bool = False


def execute_http_request(
    *,
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout_seconds: int,
    follow_redirects: bool,
) -> HttpExecutionResult:
    settings = get_settings()
    hostname, _port, addresses = resolve_destination(url)
    parsed = urlparse(url)
    last_error: HttpExecutionResult | None = None
    for address in addresses:
        pinned = parsed._replace(netloc=_netloc(address, parsed.port))
        pinned_url = urlunparse(pinned)
        request_headers = dict(headers)
        request_headers["Host"] = hostname if parsed.port is None else f"{hostname}:{parsed.port}"
        try:
            with httpx.Client(
                timeout=httpx.Timeout(timeout_seconds),
                follow_redirects=False,
                verify=True,
            ) as client:
                response = client.request(
                    method,
                    pinned_url,
                    headers=request_headers,
                    content=body,
                    extensions={"sni_hostname": hostname} if parsed.scheme == "https" else None,
                )
            if follow_redirects and response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    return _from_response(response, settings.delivery_response_max_bytes)
                next_url = str(httpx.URL(url).join(location))
                resolve_destination(next_url)
                return execute_http_request(
                    method="GET" if response.status_code in {301, 302, 303} else method,
                    url=next_url,
                    headers=headers,
                    body=None if response.status_code in {301, 302, 303} else body,
                    timeout_seconds=timeout_seconds,
                    follow_redirects=False,
                )
            return _from_response(response, settings.delivery_response_max_bytes)
        except httpx.ConnectTimeout as exc:
            last_error = HttpExecutionResult(None, {}, None, "connect_timeout", str(exc), False)
        except httpx.ConnectError as exc:
            last_error = HttpExecutionResult(None, {}, None, "connection_error", str(exc), False)
        except httpx.ReadTimeout as exc:
            return HttpExecutionResult(None, {}, None, "read_timeout", str(exc), True)
        except httpx.RemoteProtocolError as exc:
            return HttpExecutionResult(None, {}, None, "remote_protocol_error", str(exc), True)
        except DestinationValidationError:
            raise
        except httpx.HTTPError as exc:
            last_error = HttpExecutionResult(None, {}, None, "http_error", str(exc), True)
    return last_error or HttpExecutionResult(None, {}, None, "connection_error", "Destination request failed", False)


def _from_response(response: httpx.Response, limit: int) -> HttpExecutionResult:
    raw = response.content[: limit + 1]
    try:
        text = raw.decode(response.encoding or "utf-8", errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
    if len(response.content) > limit:
        text = text[:limit] + "…"
    return HttpExecutionResult(
        status_code=response.status_code,
        headers={key: value for key, value in response.headers.items()},
        body=text,
        transmitted=True,
    )


def _netloc(address: str, port: int | None) -> str:
    host = f"[{address}]" if ":" in address else address
    if port is None:
        return host
    return f"{host}:{port}"
