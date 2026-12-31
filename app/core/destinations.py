import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.templates import PLACEHOLDER_PATTERN

BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
}


class DestinationValidationError(ValueError):
    pass


def validate_url_template(url: str) -> str:
    cleaned = url.strip()
    if not cleaned:
        raise DestinationValidationError("Destination URL is required")
    if len(cleaned) > 2048:
        raise DestinationValidationError("Destination URL is too long")
    probe = PLACEHOLDER_PATTERN.sub("placeholder", cleaned)
    if "{{" in probe or "}}" in probe:
        raise DestinationValidationError("Destination URL contains an invalid placeholder")
    parsed = urlparse(probe)
    if parsed.scheme not in {"http", "https"}:
        raise DestinationValidationError("Destination URL must use HTTP or HTTPS")
    if parsed.username or parsed.password:
        raise DestinationValidationError("Destination URL must not include credentials")
    if not parsed.hostname:
        raise DestinationValidationError("Destination URL must include a hostname")
    _reject_blocked_hostname(parsed.hostname)
    if _is_literal_ip(parsed.hostname):
        _reject_blocked_ip(parsed.hostname)
    return cleaned


def resolve_destination(url: str) -> tuple[str, int, list[str]]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise DestinationValidationError("Resolved URL must use HTTP or HTTPS")
    if not parsed.hostname:
        raise DestinationValidationError("Resolved URL must include a hostname")
    hostname = parsed.hostname
    _reject_blocked_hostname(hostname)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if _is_literal_ip(hostname):
        _reject_blocked_ip(hostname)
        return hostname, port, [hostname]
    try:
        results = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise DestinationValidationError("Unable to resolve destination host") from exc
    addresses: list[str] = []
    for result in results:
        address = result[4][0]
        _reject_blocked_ip(address)
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise DestinationValidationError("Unable to resolve destination host")
    return hostname, port, addresses


def validate_resolved_destination(url: str) -> None:
    resolve_destination(url)


def _reject_blocked_hostname(hostname: str) -> None:
    if get_settings().delivery_allow_private_destinations:
        lowered = hostname.strip(".").lower()
        if lowered in {"metadata.google.internal", "metadata"}:
            raise DestinationValidationError("Destination host is not allowed")
        return
    lowered = hostname.strip(".").lower()
    if lowered in BLOCKED_HOSTS or lowered.endswith(".localhost") or lowered.endswith(".local"):
        raise DestinationValidationError("Destination host is not allowed")
    if lowered.endswith(".internal") or lowered.endswith(".localdomain"):
        raise DestinationValidationError("Destination host is not allowed")


def _is_literal_ip(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        return False


def _reject_blocked_ip(address: str) -> None:
    ip = ipaddress.ip_address(address)
    if ip.version == 4 and ip in ipaddress.ip_network("169.254.169.254/32"):
        raise DestinationValidationError("Destination address is not allowed")
    if ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        raise DestinationValidationError("Destination address is not allowed")
    if get_settings().delivery_allow_private_destinations:
        return
    if ip.is_private or ip.is_loopback:
        raise DestinationValidationError("Destination address is not allowed")
