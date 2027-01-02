"""URL allowlisting and SSRF guards for RSS, web scrape, and media download."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

BLOCKED_HOST_SUFFIXES = (
    "youtube.com",
    "youtu.be",
    "reddit.com",
    "redd.it",
)
PRIVATE_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)


class UnsafeUrlError(ValueError):
    """Raised when a URL is blocked, private, or outside the allowlist."""


def hostname_of(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise UnsafeUrlError("URL is missing a host")
    return host


def _host_blocked(host: str) -> bool:
    return any(host == suffix or host.endswith("." + suffix) for suffix in BLOCKED_HOST_SUFFIXES)


def _ip_blocked(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
        return True
    return any(address in network for network in PRIVATE_NETWORKS)


def resolve_host_ips(host: str) -> list[str]:
    if _ip_blocked(host):
        raise UnsafeUrlError("private network addresses are blocked")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"could not resolve host: {host}") from exc
    addresses = []
    for info in infos:
        ip = info[4][0]
        if ip not in addresses:
            addresses.append(ip)
    if not addresses:
        raise UnsafeUrlError(f"could not resolve host: {host}")
    for ip in addresses:
        if _ip_blocked(ip):
            raise UnsafeUrlError("private network addresses are blocked")
    return addresses


def assert_public_http_url(url: str, *, allowed_hosts: set[str] | None = None) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeUrlError("only http and https URLs are allowed")
    host = hostname_of(url)
    if host in {"localhost", "localhost.localdomain"} or _host_blocked(host):
        raise UnsafeUrlError(f"blocked host: {host}")
    if allowed_hosts is not None:
        allowed = {item.strip().lower().rstrip(".") for item in allowed_hosts if item.strip()}
        if not any(host == item or host.endswith("." + item) for item in allowed):
            raise UnsafeUrlError(f"host is not in the allowlist: {host}")
    resolve_host_ips(host)
    return url.strip()


def assert_redirect_chain(urls: list[str], *, allowed_hosts: set[str] | None = None) -> None:
    for url in urls:
        assert_public_http_url(url, allowed_hosts=allowed_hosts)
