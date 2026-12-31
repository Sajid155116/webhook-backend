from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlparse, urlunparse

SUPPORTED_FLAGS = {
    "-X",
    "--request",
    "-H",
    "--header",
    "-d",
    "--data",
    "--data-raw",
    "--data-binary",
    "--data-ascii",
    "--url",
    "-u",
    "--user",
    "-G",
    "--get",
    "--json",
}

NOOP_FLAGS = {
    "-s",
    "--silent",
    "-S",
    "--show-error",
    "-v",
    "--verbose",
    "-i",
    "--include",
    "-f",
    "--fail",
    "--compressed",
    "--globoff",
}


class CurlParseError(ValueError):
    pass


@dataclass
class ParsedCurl:
    http_method: str = "GET"
    url: str = ""
    query_params: list[dict[str, str | bool]] = field(default_factory=list)
    headers: list[dict[str, str | bool]] = field(default_factory=list)
    body_type: str = "none"
    body_template: str | dict | list | None = None
    auth_type: str = "none"
    auth_config: dict[str, str] = field(default_factory=dict)
    follow_redirects: bool = False
    warnings: list[str] = field(default_factory=list)


def parse_curl(command: str) -> ParsedCurl:
    tokens = tokenize_curl(command)
    if not tokens:
        raise CurlParseError("cURL command is empty")
    if tokens[0] != "curl":
        raise CurlParseError("Command must start with curl")

    method: str | None = None
    url = ""
    headers: list[tuple[str, str]] = []
    data_parts: list[str] = []
    user: str | None = None
    get_mode = False
    json_mode = False
    follow_redirects = False
    index = 1

    while index < len(tokens):
        token = tokens[index]
        if token in NOOP_FLAGS or token == "-sS":
            index += 1
            continue
        if token in {"-X", "--request"}:
            method = _require_value(tokens, index, token).upper()
            index += 2
            continue
        if token.startswith("-X") and token != "-X":
            method = token[2:].upper()
            index += 1
            continue
        if token in {"-H", "--header"}:
            headers.append(_split_header(_require_value(tokens, index, token)))
            index += 2
            continue
        if token in {"-d", "--data", "--data-raw", "--data-binary", "--data-ascii"}:
            data_parts.append(_require_value(tokens, index, token))
            index += 2
            continue
        if token == "--json":
            data_parts.append(_require_value(tokens, index, token))
            json_mode = True
            index += 2
            continue
        if token == "--url":
            url = _require_value(tokens, index, token)
            index += 2
            continue
        if token in {"-u", "--user"}:
            user = _require_value(tokens, index, token)
            index += 2
            continue
        if token in {"-G", "--get"}:
            get_mode = True
            index += 1
            continue
        if token in {"-L", "--location"}:
            follow_redirects = True
            index += 1
            continue
        if token.startswith("-"):
            raise CurlParseError(f"Unsupported or ambiguous cURL option: {token}")
        if not url:
            url = token
            index += 1
            continue
        raise CurlParseError(f"Unexpected cURL argument: {token}")

    if not url:
        raise CurlParseError("cURL command must include a URL")

    parsed = ParsedCurl()
    parsed.url, parsed.query_params = _split_url(url)
    for key, value in headers:
        parsed.headers.append(
            {
                "enabled": True,
                "key": key,
                "value": value,
                "description": "",
                "sensitive": _is_sensitive_header(key),
            }
        )

    body = "&".join(data_parts) if data_parts else None
    if get_mode and body:
        parsed.query_params.extend(_params_from_query(body))
        body = None
        method = method or "GET"
    elif body is not None:
        method = method or "POST"
    else:
        method = method or "GET"

    parsed.http_method = method
    content_type = _header_value(parsed.headers, "content-type")
    if body is None:
        parsed.body_type = "none"
        parsed.body_template = None
    elif json_mode or (content_type and "application/json" in content_type.lower()) or _looks_like_json(body):
        parsed.body_type = "json"
        parsed.body_template = body
    elif content_type and "application/x-www-form-urlencoded" in content_type.lower():
        parsed.body_type = "form"
        parsed.body_template = body
    else:
        parsed.body_type = "raw"
        parsed.body_template = body

    parsed.auth_type, parsed.auth_config, parsed.headers, warnings = _extract_auth(parsed.headers, user)
    parsed.follow_redirects = follow_redirects
    parsed.warnings = warnings
    if follow_redirects:
        parsed.warnings.append("Imported command follows redirects. Redirect following is enabled for this endpoint.")
    if any(item.get("sensitive") for item in parsed.headers) or parsed.auth_type != "none":
        parsed.warnings.append("Imported command contains credentials. Review them before saving.")
    return parsed


def tokenize_curl(command: str) -> list[str]:
    text = command.replace("\\\r\n", " ").replace("\\\n", " ").strip()
    tokens: list[str] = []
    current: list[str] = []
    quote: str | None = None
    escaped = False

    for char in text:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\" and quote != "'":
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = None
            else:
                current.append(char)
            continue
        if char in {"'", '"'}:
            quote = char
            continue
        if char.isspace():
            if current:
                tokens.append("".join(current))
                current = []
            continue
        current.append(char)

    if escaped or quote:
        raise CurlParseError("cURL command has an unclosed quote or escape")
    if current:
        tokens.append("".join(current))
    return tokens


def _require_value(tokens: list[str], index: int, option: str) -> str:
    if index + 1 >= len(tokens):
        raise CurlParseError(f"cURL option {option} requires a value")
    return tokens[index + 1]


def _split_header(raw: str) -> tuple[str, str]:
    if ":" not in raw:
        raise CurlParseError(f"Invalid header: {raw}")
    key, value = raw.split(":", 1)
    key = key.strip()
    if not key:
        raise CurlParseError("Header name is required")
    return key, value.strip()


def _split_url(url: str) -> tuple[str, list[dict[str, str | bool]]]:
    parsed = urlparse(url)
    query_params = _params_from_query(parsed.query)
    cleaned = urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, "", parsed.fragment))
    return cleaned, query_params


def _params_from_query(query: str) -> list[dict[str, str | bool]]:
    params: list[dict[str, str | bool]] = []
    for key, value in parse_qsl(query, keep_blank_values=True):
        params.append({"enabled": True, "key": key, "value": value, "description": ""})
    return params


def _header_value(headers: list[dict[str, str | bool]], name: str) -> str | None:
    for header in headers:
        if str(header["key"]).lower() == name:
            return str(header["value"])
    return None


def _looks_like_json(value: str) -> bool:
    stripped = value.strip()
    return (stripped.startswith("{") and stripped.endswith("}")) or (
        stripped.startswith("[") and stripped.endswith("]")
    )


def _is_sensitive_header(name: str) -> bool:
    lowered = name.lower()
    return lowered in {"authorization", "proxy-authorization", "x-api-key", "api-key", "cookie"}


def _extract_auth(
    headers: list[dict[str, str | bool]],
    user: str | None,
) -> tuple[str, dict[str, str], list[dict[str, str | bool]], list[str]]:
    warnings: list[str] = []
    remaining: list[dict[str, str | bool]] = []
    auth_type = "none"
    auth_config: dict[str, str] = {}

    if user is not None:
        username, _, password = user.partition(":")
        auth_type = "basic"
        auth_config = {"username": username, "password": password}
        warnings.append("Imported basic authentication credentials.")

    for header in headers:
        key = str(header["key"])
        value = str(header["value"])
        lowered = key.lower()
        if lowered == "authorization" and value.lower().startswith("bearer "):
            auth_type = "bearer"
            auth_config = {"token": value[7:].strip()}
            warnings.append("Imported bearer token from Authorization header.")
            continue
        if lowered == "authorization" and value.lower().startswith("basic "):
            auth_type = "basic"
            warnings.append("Imported basic authentication header. Re-enter credentials if decoding is incomplete.")
            continue
        remaining.append(header)
    return auth_type, auth_config, remaining, warnings
