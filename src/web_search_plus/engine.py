"""Reusable asynchronous search and extraction orchestration."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, replace
from datetime import datetime, timezone
from itertools import zip_longest
from urllib.parse import quote, urldefrag

import httpx

from .cache import Cache, cache_key
from .direct import extract_direct, public_ips
from .errors import Attempt, Failure
from .http import HTTP
from .providers import EXTRACT_ADAPTERS, PROVIDER_RANGES, SEARCH_ADAPTERS, TIME_RANGES, Search
from .settings import KEYS, Settings, number
from .urls import domain, host_name, http_url, matches_domain, result_identity, serper_source

Operation = Callable[[str], Awaitable[list[dict]]]


class Engine:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        """Use a trusted client without proxies, custom auth, or HTTP/2 for direct extraction."""
        self.settings = settings
        self.client = client
        self.cache = Cache(settings.cache_dir)

    async def search(
        self, request: Search, *, budget: float | None = None,
        request_timeout: float | None = None, retries: int | None = None,
    ) -> dict:
        request = _validate_search(request)
        http, deadline, retries = self._limits(budget, request_timeout, retries)

        async def execute(provider: str) -> list[dict]:
            items = await SEARCH_ADAPTERS[provider](
                http, request, self.settings.credentials[provider],
            )
            return _normalize_results(items, request, provider)

        identity = {"operation": "search", **{
            key: value for key, value in asdict(request).items()
            if key not in {"provider", "fallback", "cache", "research"}
        }}
        return await self._route(
            execute, request.provider, request.fallback, self.settings.search_order,
            identity, request.cache, deadline, retries, time_range=request.time_range,
            research_count=request.count if request.research else None,
        )

    async def extract(
        self, url: str, *, provider: str = "auto", fallback: bool = False, cache: bool = True,
        budget: float | None = None, request_timeout: float | None = None,
        retries: int | None = None,
    ) -> dict:
        if http_url(url) is None or provider not in {"auto", "direct", *EXTRACT_ADAPTERS}:
            raise Failure("invalid_input")
        http, deadline, retries = self._limits(budget, request_timeout, retries)

        target = urldefrag(url).url

        async def execute(candidate: str) -> list[dict]:
            if candidate == "direct":
                page = await extract_direct(http, target)
            else:
                # Check before disclosing the source URL to any managed extractor.
                await public_ips(target, http.timeout)
                page = await EXTRACT_ADAPTERS[candidate](
                    http, target, self.settings.credentials[candidate],
                )
            return [dict(page, provider=candidate)]

        return await self._route(
            execute, provider, fallback, self.settings.extract_order,
            {"operation": "extract", "requested_url": url}, cache, deadline, retries,
        )

    def _limits(self, budget, request_timeout, retries) -> tuple[HTTP, float, int]:
        try:
            budget = number("budget", self.settings.budget if budget is None else budget)
            timeout = number("request_timeout", self.settings.request_timeout
                             if request_timeout is None else request_timeout)
            retries = number("retries", self.settings.retries if retries is None else retries)
        except (ValueError, OverflowError):
            raise Failure("invalid_input") from None
        return HTTP(self.client, timeout), asyncio.get_running_loop().time() + budget, retries

    async def _route(
        self, execute: Operation, requested: str, fallback: bool, order: tuple[str, ...],
        identity: dict, use_cache: bool, deadline: float, retries: int, *,
        time_range: str | None = None, research_count: int | None = None,
    ) -> dict:
        attempts: list[Attempt] = []
        missing: list[str] = []
        failures: list[Failure] = []
        empty = None
        collected: list[dict] = []
        use_cache = use_cache and self.settings.cache_ttl > 0
        for provider in _candidates(requested, fallback, order):
            if time_range is not None and time_range not in PROVIDER_RANGES[provider]:
                attempts.append(Attempt(provider, "unsupported_time_range"))
                continue
            credential = self.settings.credentials.get(provider)
            if provider != "direct" and credential is None:
                attempts.append(Attempt(provider, "configuration_missing"))
                missing.append(KEYS[provider])
                continue
            key = cache_key(dict(identity, provider=provider), credential)
            payload = self.cache.get(key, self.settings.cache_ttl) if use_cache else None
            if payload is None:
                try:
                    items = await _attempt(execute, provider, deadline, retries)
                except Failure as error:
                    failures.append(error)
                    attempts.append(Attempt(provider, error.code, error.http_status))
                    if error.code in {"budget_exhausted", "source_unsafe", "source_not_found"}:
                        break
                    continue
                payload = {"results": self._redact(items),
                           "retrieved_at": datetime.now(timezone.utc).isoformat(), "cached": False}
                if use_cache:
                    self.cache.put(key, payload)
            else:
                payload = dict(payload, results=self._redact(payload["results"]), cached=True)

            attempts.append(Attempt(provider, "success" if payload["results"] else "empty"))
            response = {"schema_version": 1, "operation": identity["operation"],
                        "provider": provider, **payload}
            if identity["operation"] == "search":
                response["query"] = self._redact(identity["query"])
            else:
                response["requested_url"] = self._redact(identity["requested_url"])
            if research_count is not None:
                collected.append(response)
            elif payload["results"]:
                return _with_attempts(response, attempts)
            if not payload["results"] and empty is None:
                empty = response

        if collected:
            return _research_result(collected, attempts, research_count)
        if empty is not None:
            return _with_attempts(empty, attempts)
        if failures:
            terminal = failures[-1] if failures[-1].code in {
                "budget_exhausted", "source_unsafe", "source_not_found",
            } else failures[0]
            raise Failure(terminal.code, http_status=terminal.http_status, attempts=tuple(attempts))
        if not missing:
            raise Failure("invalid_input", attempts=tuple(attempts))
        raise Failure("configuration_missing", required=tuple(missing), attempts=tuple(attempts))

    def _redact(self, value):
        secrets = sorted((key for provider, key in self.settings.credentials.items()
                          if provider != "searxng"), key=len, reverse=True)
        return _redact(value, secrets)


def _validate_search(request: Search) -> Search:
    try:
        query = request.query.strip()
        if (not query or len(query) > 1000 or request.provider not in {"auto", *SEARCH_ADAPTERS}
                or request.time_range not in (None, *TIME_RANGES)
                or (request.research and (request.provider != "auto" or request.fallback))):
            raise ValueError
        include = tuple(dict.fromkeys(domain(item) for item in request.include_domains))
        exclude = tuple(dict.fromkeys(domain(item) for item in request.exclude_domains))
        if (len(include) + len(exclude) > 20
                or any(any(matches_domain(name, rule) for rule in exclude) for name in include)):
            raise ValueError
        count = number("count", request.count)
    except (AttributeError, TypeError, ValueError, OverflowError):
        raise Failure("invalid_input") from None
    return replace(request, query=query, count=count, include_domains=include, exclude_domains=exclude)


def _candidates(requested: str, fallback: bool, order: tuple[str, ...]) -> tuple[str, ...]:
    if requested == "auto":
        return order
    return (requested, *(provider for provider in order if provider != requested)) if fallback else (
        requested,
    )


def _normalize_results(items: list[dict], search: Search, provider: str) -> list[dict]:
    results = []
    seen = set()
    for item in items:
        url = serper_source(item.get("url")) if provider == "serper" else item.get("url")
        parts = http_url(url)
        if parts is None:
            continue
        host = host_name(parts.hostname)
        if search.include_domains and not any(matches_domain(host, name)
                                              for name in search.include_domains):
            continue
        if any(matches_domain(host, name) for name in search.exclude_domains):
            continue
        identity = result_identity(parts)
        if identity in seen:
            continue
        seen.add(identity)
        results.append(dict(item, provider=provider, url=url))
        if len(results) >= search.count:
            break
    return results


def _with_attempts(result: dict, attempts: list[Attempt]) -> dict:
    return dict(result, attempts=[item.as_dict() for item in attempts])


def _research_result(collected: list[dict], attempts: list[Attempt], count: int) -> dict:
    sources = [[dict(item, retrieved_at=batch["retrieved_at"], cached=batch["cached"])
                for item in batch["results"]] for batch in collected]
    seen = set()
    results = []
    for row in zip_longest(*sources):
        for item in row:
            if item is None:
                continue
            parts = http_url(item["url"])
            identity = result_identity(parts) if parts else item["url"]
            if identity not in seen and len(results) < count:
                seen.add(identity)
                results.append(item)
    providers = [batch["provider"] for batch in collected]
    result = dict(collected[0], mode="research", providers=providers,
                  provider=providers[0] if len(providers) == 1 else None,
                  retrieved_at=max(batch["retrieved_at"] for batch in collected),
                  cached=all(batch["cached"] for batch in collected), results=results)
    return _with_attempts(result, attempts)


def _redact(value, secrets: list[str]):
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[redacted]").replace(quote(secret, safe=""), "[redacted]")
        return value
    if isinstance(value, list):
        return [_redact(item, secrets) for item in value]
    if isinstance(value, dict):
        return {key: _redact(item, secrets) if key != "provider" else item
                for key, item in value.items()}
    return value


async def _attempt(execute: Operation, provider: str, deadline: float, retries: int) -> list[dict]:
    try:
        async with asyncio.timeout_at(deadline):
            for index in range(retries + 1):
                if asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError
                try:
                    items = await execute(provider)
                    if asyncio.get_running_loop().time() >= deadline:
                        raise TimeoutError
                    return items
                except Failure as error:
                    retryable = error.code == "network_failure" or (
                        error.code == "upstream_failure" and error.http_status in {500, 502, 503, 504}
                    )
                    if not retryable or index == retries:
                        raise
                    await asyncio.sleep(0.05 * (2 ** index))
    except TimeoutError:
        raise Failure("budget_exhausted") from None
