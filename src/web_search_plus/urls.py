"""URL and domain validation adapted from the upstream URL helpers.

Copyright (c) 2026 Robby. MIT, see LICENSE.
"""

import ipaddress
import re
from urllib.parse import SplitResult, parse_qs, unquote, urlsplit

import idna

_DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
                     r"(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})")
_HOST = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*"
                   r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_GOOGLE_HOST = re.compile(r"(?:www\.)?google\.(?:[a-z]{2,63}|(?:co|com)\.[a-z]{2})\Z")
_BAD_URL = re.compile(r"[\x00-\x20\x7f-\x9f\ufffd\\]")
_BAD_ESCAPED_URL = re.compile(r"[\x00-\x1f\x7f-\x9f\ufffd\\]")


def host_name(value: str) -> str:
    host = value.rstrip(".").lower()
    if host.isascii():
        return host
    return idna.encode(host, uts46=True).decode("ascii")


def domain(value: str) -> str:
    name = host_name(value)
    if not _DOMAIN.fullmatch(name):
        raise ValueError("Use a domain such as example.com.")
    return name


def http_url(value: object) -> SplitResult | None:
    if not isinstance(value, str) or not value or _BAD_URL.search(value):
        return None
    if _BAD_ESCAPED_URL.search(unquote(value)):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in {"https", "http"} or not parts.hostname:
            return None
        if parts.username is not None or parts.password is not None or "%" in parts.netloc:
            return None
        host = host_name(parts.hostname)
        if parts.port == 0 or not host:
            return None
        if not _HOST.fullmatch(host):
            ipaddress.ip_address(host)
        return parts
    except ValueError:
        return None


def serper_source(url: object) -> object:
    parts = http_url(url)
    if not parts or not _GOOGLE_HOST.fullmatch(host_name(parts.hostname)):
        return url
    if parts.path == "/goto":
        return None  # Opaque Google token with no locally recoverable destination.
    if parts.path == "/url":
        params = parse_qs(parts.query)
        target = (params.get("q") or params.get("url") or [None])[0]
        destination = http_url(target)
        if not destination or (_GOOGLE_HOST.fullmatch(host_name(destination.hostname))
                               and destination.path in {"/goto", "/url"}):
            return None
        return target
    return url


def matches_domain(host: str, candidate: str) -> bool:
    return host == candidate or host.endswith("." + candidate)


def result_identity(parts: SplitResult) -> tuple:
    return host_name(parts.hostname), parts.port, parts.path or "/", parts.query


def public_address(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return public_address(str(ip.ipv4_mapped))
        if (ip.sixtofour or ip.teredo or ip.is_site_local or ip in _COMPATIBLE
                or ip in _NAT64 or ip in _NAT64_LOCAL):
            return False
    return ip.is_global and not ip.is_multicast


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
_COMPATIBLE = ipaddress.ip_network("::/96")
