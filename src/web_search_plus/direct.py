"""Extract readable text from a public, static page."""

import asyncio
import socket
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from .errors import Failure
from .http import HTTP, Response
from .urls import http_url, public_address

_REDIRECTS = {301, 302, 303, 307, 308}


async def public_ips(url: str, timeout: float) -> tuple[str, ...]:
    parts = http_url(url)
    if parts is None:
        raise Failure("source_unsafe")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        host = httpx.URL(url).raw_host.decode("ascii")
        async with asyncio.timeout(timeout):
            records = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM,
            )
        ips = tuple(dict.fromkeys(record[4][0] for record in records))
        if not ips or not all(public_address(ip) for ip in ips):
            raise Failure("source_unsafe")
        return ips
    except httpx.InvalidURL:
        raise Failure("source_unsafe") from None
    except (OSError, ValueError):
        raise Failure("network_failure") from None


async def _pinned_request(http: HTTP, url: str, ips: tuple[str, ...]) -> Response:
    target = httpx.URL(url)
    # Connect only to a checked IP, keeping origin Host and TLS certificate validation.
    headers = {"Host": target.netloc.decode("ascii"), "Accept": "text/html,text/plain",
               "Connection": "close"}
    for ip in ips[:2]:
        try:
            return await http.request(
                "GET", target.copy_with(host=ip), headers=headers,
                extensions={"sni_hostname": target.raw_host.decode("ascii")},
            )
        except Failure as error:
            if error.code != "network_failure":
                raise
    raise Failure("network_failure")


def _read_page(response: Response, url: str) -> dict:
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type == "text/plain":
        try:
            text = response.body.decode(response.charset or "utf-8", errors="replace").strip()
        except LookupError:
            text = response.body.decode("utf-8", errors="replace").strip()
        if text:
            return {"url": url, "content": text}
    if content_type in {"text/html", "application/xhtml+xml", ""}:
        soup = BeautifulSoup(response.body, "html.parser", from_encoding=response.charset)
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        description = soup.find("meta", attrs={"name": "description"})
        published = soup.find("meta", property="article:published_time")
        fields = (("title", title), ("description", description and description.get("content")),
                  ("published_at", published and published.get("content")))
        for node in soup.select(
            "head, script, style, nav, footer, aside, noscript, form, template, [hidden]"
        ):
            node.decompose()
        body = soup.find("article") or soup.find("main") or soup.body or soup
        for block in body.select("h1, h2, h3, h4, h5, h6, p, div, li, pre, blockquote, tr, br"):
            block.insert_before("\n")
            block.append("\n")
        text = "\n\n".join(
            line for line in (" ".join(line.split()) for line in body.get_text().splitlines()) if line
        )
        if text:
            page = {"url": url, "content": text}
            for name, value in fields:
                if isinstance(value, str) and value.strip():
                    page[name] = value.strip()
            return page
    raise Failure("source_unavailable", http_status=response.status)


async def extract_direct(http: HTTP, url: str) -> dict:
    current = url
    for _ in range(5):
        response = await _pinned_request(http, current, await public_ips(current, http.timeout))
        status = response.status
        location = response.headers.get("location")
        if status in _REDIRECTS and location:
            try:
                current = urljoin(current, location)
            except ValueError:
                raise Failure("source_unsafe") from None
            continue
        if status in {404, 410}:
            raise Failure("source_not_found", http_status=status)
        if status >= 500:
            raise Failure("upstream_failure", http_status=status)
        if not 200 <= status < 300:
            raise Failure("source_unavailable", http_status=status)
        return _read_page(response, current)
    raise Failure("source_unavailable")
