"""Standalone adapters for the upstream search and extraction wire protocols.

Copyright (c) 2026 Robby. MIT, see LICENSE.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .errors import Failure
from .http import HTTP, ErrorCodes
from .urls import http_url

TIME_RANGES = ("hour", "day", "week", "month", "year")
PROVIDER_RANGES = {
    "brave": TIME_RANGES[1:],
    "serper": TIME_RANGES,
    "firecrawl": TIME_RANGES,
    "exa": TIME_RANGES,
    "tavily": TIME_RANGES[1:],
    "searxng": ("day", "week", "month", "year"),
}
_DURATION = {"hour": 1, "day": 24, "week": 168, "month": 720, "year": 8760}


@dataclass(frozen=True)
class Search:
    query: str
    provider: str = "auto"
    count: int = 5
    time_range: str | None = None
    include_domains: tuple[str, ...] = ()
    exclude_domains: tuple[str, ...] = ()
    fallback: bool = False
    cache: bool = True
    research: bool = False


def _site_query(search: Search) -> str:
    include = " OR ".join("site:" + value for value in search.include_domains)
    exclude = " ".join("-site:" + value for value in search.exclude_domains)
    return " ".join(part for part in (search.query, f"({include})" if include else "", exclude)
                    if part)


def _optional_fields(item: dict, **fields: str) -> dict:
    return {target: item[source] for target, source in fields.items()
            if isinstance(item.get(source), str) and item[source].strip()}


def _results(data: dict, field: str, *, missing_ok: bool = False) -> list:
    items = data.get(field, [] if missing_ok else None)
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise Failure("upstream_failure")
    return items


async def brave(http: HTTP, search: Search, key: str) -> list[dict]:
    params = {"q": _site_query(search), "count": search.count, "safesearch": "moderate",
              "spellcheck": 1}
    if search.time_range:
        freshness = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}
        params["freshness"] = freshness[search.time_range]
    if len(params["q"]) > 600 or len(params["q"].split()) > 75:
        raise Failure("invalid_input")
    data = await http.json("GET", "https://api.search.brave.com/res/v1/web/search",
                           params=params, headers={"X-Subscription-Token": key})
    web = data.get("web") or {}
    if not isinstance(web, dict) or not data.keys() & {"web", "type", "query", "mixed"}:
        raise Failure("upstream_failure")
    results = []
    for item in _results(web, "results", missing_ok=True):
        info = _optional_fields(item, title="title", snippet="description",
                                published_at="page_age", date="age")
        if "snippet" not in info:
            info.update(_optional_fields(item, snippet="snippet"))
        extras = item.get("extra_snippets")
        if isinstance(extras, list) and extras and isinstance(extras[0], str) and extras[0].strip():
            info["snippet"] = " ... ".join(filter(None, (info.get("snippet"), extras[0])))
        results.append({"url": item.get("url"), **info})
    return results


async def serper(http: HTTP, search: Search, key: str) -> list[dict]:
    body = {"q": _site_query(search), "num": search.count, "autocorrect": True}
    if search.time_range:
        body["tbs"] = "qdr:" + search.time_range[0]
    data = await http.json("POST", "https://google.serper.dev/search", json=body,
                           headers={"X-API-KEY": key})
    if "organic" not in data and "searchParameters" not in data:
        raise Failure("upstream_failure")
    return [{"url": item.get("link"), **_optional_fields(item, title="title", snippet="snippet",
                                                       date="date")}
            for item in _results(data, "organic", missing_ok=True)]


async def tavily(http: HTTP, search: Search, key: str) -> list[dict]:
    body = {"query": search.query, "max_results": search.count, "search_depth": "basic",
            "topic": "general", "include_images": False, "include_answer": False,
            "include_published_date": True,
            "include_raw_content": False}
    if search.include_domains:
        body["include_domains"] = list(search.include_domains)
    if search.exclude_domains:
        body["exclude_domains"] = list(search.exclude_domains)
    if search.time_range:
        body["time_range"] = search.time_range
    data = await http.json("POST", "https://api.tavily.com/search", json=body,
                           headers={"Authorization": f"Bearer {key}"})
    return [{"url": item.get("url"), **_optional_fields(
        item, title="title", snippet="content", content="raw_content",
        published_at="published_date")}
        for item in _results(data, "results")]


async def exa(http: HTTP, search: Search, key: str) -> list[dict]:
    body = {"query": search.query, "numResults": search.count, "type": "auto",
            "contents": {"text": {"maxCharacters": 2000},
                         "highlights": True}}
    if search.time_range:
        end = datetime.now(timezone.utc)
        body["startPublishedDate"] = (end - timedelta(hours=_DURATION[search.time_range])).isoformat()
        body["endPublishedDate"] = end.isoformat()
    if search.include_domains:
        body["includeDomains"] = list(search.include_domains)
    if search.exclude_domains:
        body["excludeDomains"] = list(search.exclude_domains)
    data = await http.json("POST", "https://api.exa.ai/search", json=body,
                           headers={"x-api-key": key})
    results = []
    for item in _results(data, "results"):
        info = _optional_fields(item, title="title", content="text",
                                published_at="publishedDate", author="author")
        highlights = item.get("highlights")
        if isinstance(highlights, list):
            actual = [text for text in highlights if isinstance(text, str) and text.strip()]
            if actual:
                info["snippet"] = " ... ".join(actual[:2])
        results.append({"url": item.get("url"), **info})
    return results


async def searxng(http: HTTP, search: Search, instance: str) -> list[dict]:
    params = {"q": _site_query(search), "format": "json", "safesearch": "0"}
    if search.time_range:
        params["time_range"] = search.time_range
    data = await http.json("GET", instance.rstrip("/") + "/search", params=params)
    return [{"url": item.get("url"), **_optional_fields(
        item, title="title", snippet="content", published_at="publishedDate", engine="engine")}
        for item in _results(data, "results")]


async def extract_serper(http: HTTP, url: str, key: str) -> dict:
    data = await http.json(
        "POST", "https://scrape.serper.dev", json={"url": url, "includeMarkdown": True},
        headers={"X-API-KEY": key},
    )
    metadata = data.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    for field in ("markdown", "text", "content"):
        info = _optional_fields(data, content=field, title="title")
        if "content" in info:
            info.update(_optional_fields(metadata, title="title", description="description",
                                         published_at="publishedTime"))
            source = data.get("url")
            return {"url": source if http_url(source) else url, **info}
    raise Failure("source_unavailable")


async def extract_tavily(http: HTTP, url: str, key: str) -> dict:
    data = await http.json("POST", "https://api.tavily.com/extract",
                           json={"urls": [url], "include_images": False, "include_published_date": True},
                           headers={"Authorization": f"Bearer {key}"})
    for item in _results(data, "results", missing_ok=True):
        info = _optional_fields(item, title="title", content="raw_content",
                                published_at="published_date")
        if "content" not in info:
            info.update(_optional_fields(item, content="content"))
        if "content" in info:
            source = item.get("url")
            return {"url": source if http_url(source) else url, **info}
    failed = _results(data, "failed_results", missing_ok=True)
    for item in failed:
        message = item.get("error")
        if isinstance(message, str):
            if re.search(r"\b(?:404|410)\b", message):
                raise Failure("source_not_found")
    raise Failure("source_unavailable")


async def _firecrawl_request(
    http: HTTP, endpoint: str, key: str, body: dict, *, error_codes: ErrorCodes | None = None,
) -> dict:
    response = await http.json("POST", f"https://api.firecrawl.dev/v2/{endpoint}",
                               json=body, headers={"Authorization": f"Bearer {key}"},
                               error_codes=error_codes)
    data = response.get("data")
    if response.get("success") is not True or not isinstance(data, dict):
        raise Failure("upstream_failure")
    return data


async def firecrawl(http: HTTP, search: Search, key: str) -> list[dict]:
    body = {"query": search.query, "limit": search.count, "sources": ["web"],
            "highlights": False, "timeout": max(1000, int(http.timeout * 1000))}
    if search.include_domains and search.exclude_domains:
        # Firecrawl's native include and exclude fields are mutually exclusive.
        body["query"] = _site_query(search)
    elif search.include_domains:
        body["includeDomains"] = list(search.include_domains)
    elif search.exclude_domains:
        body["excludeDomains"] = list(search.exclude_domains)
    if len(body["query"]) > 500:
        raise Failure("invalid_input")
    if search.time_range:
        body["tbs"] = "qdr:" + search.time_range[0]
    data = await _firecrawl_request(http, "search", key, body)
    results = []
    for item in _results(data, "web", missing_ok=True):
        info = _optional_fields(item, title="title", snippet="description", content="markdown",
                                date="date", published_at="publishedTime")
        if "snippet" not in info:
            info.update(_optional_fields(item, snippet="snippet"))
        results.append({"url": item.get("url"), **info})
    return results


async def extract_firecrawl(http: HTTP, url: str, key: str) -> dict:
    body = {"url": url, "formats": ["markdown"], "onlyMainContent": True,
            "timeout": max(1000, int(http.timeout * 1000))}
    data = await _firecrawl_request(http, "scrape", key, body, error_codes={
        (403, "UNSUPPORTED_SITE"): "source_unavailable",
        (408, "SCRAPE_TIMEOUT"): "network_failure",
    })
    metadata = data.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    status = metadata.get("statusCode")
    if isinstance(status, str) and re.fullmatch(r"[1-5][0-9]{2}", status):
        status = int(status)
    if isinstance(status, int) and status >= 400:
        code = "source_not_found" if status in {404, 410} else "source_unavailable"
        raise Failure(code, http_status=status)
    info = _optional_fields(data, content="markdown")
    if not info:
        raise Failure("source_unavailable")
    source = next((candidate for candidate in (metadata.get("url"), metadata.get("sourceURL"))
                   if http_url(candidate)), url)
    return {"url": source, **info, **_optional_fields(
        metadata, title="title", description="description", published_at="publishedTime",
    )}


SEARCH_ADAPTERS = {
    "brave": brave, "serper": serper, "exa": exa, "tavily": tavily, "searxng": searxng,
    "firecrawl": firecrawl,
}
EXTRACT_ADAPTERS = {"serper": extract_serper, "tavily": extract_tavily, "firecrawl": extract_firecrawl}
