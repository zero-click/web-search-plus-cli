"""Bounded HTTP I/O and provider error classification.

Error mapping adapted from upstream. Copyright (c) 2026 Robby. MIT, see LICENSE.
"""

import asyncio
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

import httpx

from .errors import Failure

ErrorCodes = Mapping[tuple[int, str], str]

_MAX_BODY = 2 * 1024 * 1024
_CREDIT_TEXT = re.compile(
    r"not enough credits|insufficient credits|out of credits|no credits left|"
    r"credit limit|quota exhausted|insufficient (?:balance|quota)"
)


@dataclass(frozen=True)
class Response:
    status: int
    headers: httpx.Headers
    body: bytes
    charset: str | None


class HTTP:
    def __init__(self, client: httpx.AsyncClient, timeout: float):
        self.client = client
        self.timeout = timeout

    async def request(self, method: str, url: str | httpx.URL, **kwargs) -> Response:
        headers = {"Accept-Encoding": "identity", "User-Agent": "web-search-plus-cli/0.1"}
        headers.update(kwargs.pop("headers", {}))
        try:
            async with asyncio.timeout(self.timeout):
                async with self.client.stream(
                    method, url, headers=headers, follow_redirects=False, timeout=self.timeout,
                    **kwargs,
                ) as response:
                    return await _read_response(response)
        except (httpx.InvalidURL, httpx.UnsupportedProtocol):
            raise Failure("upstream_failure") from None
        except (httpx.RequestError, TimeoutError, OSError):
            raise Failure("network_failure") from None

    async def json(
        self, method: str, url: str, *, error_codes: ErrorCodes | None = None, **kwargs,
    ) -> dict:
        response = await self.request(method, url, **kwargs)
        if not 200 <= response.status < 300:
            raise provider_failure(response.status, response.body, error_codes)
        try:
            data = json.loads(response.body)
        except (ValueError, RecursionError):
            raise Failure("upstream_failure") from None
        if not isinstance(data, dict):
            raise Failure("upstream_failure")
        if data.get("error"):
            raise provider_failure(response.status, response.body, error_codes)
        return data


async def _read_response(response: httpx.Response) -> Response:
    status = response.status_code
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if 200 <= status < 300 and encoding not in {"", "identity"}:
        raise Failure("upstream_failure", http_status=status)
    limit = _MAX_BODY if 200 <= status < 300 else 8192
    body = bytearray()
    if not 300 <= status < 400 and encoding in {"", "identity"}:
        async for chunk in response.aiter_raw() if not response.is_stream_consumed else (
            _buffered(response.content)
        ):
            if len(body) + len(chunk) > limit:
                if 200 <= status < 300:
                    raise Failure("upstream_failure", http_status=status)
                body.extend(chunk[:limit - len(body)])
                break
            body.extend(chunk)
    return Response(status, response.headers, bytes(body), response.charset_encoding)


async def _buffered(content: bytes):
    yield content


def provider_failure(
    status: int, body: bytes, error_codes: ErrorCodes | None = None,
) -> Failure:
    if error_codes:
        try:
            data = json.loads(body)
        except (ValueError, RecursionError):
            data = None
        provider_code = data.get("code") if isinstance(data, dict) else None
        if isinstance(provider_code, str):
            code = error_codes.get((status, provider_code))
            if code is not None:
                return Failure(code, http_status=status)
    if status in {402, 432, 433} or (
        status in {200, 400, 403, 429}
        and _CREDIT_TEXT.search(body[:8192].decode("utf-8", "replace").lower())
    ):
        code = "quota_exhausted"
    elif status in {401, 403}:
        code = "authentication_failed"
    elif status == 429:
        code = "rate_limited"
    else:
        code = "upstream_failure"
    return Failure(code, http_status=status)
