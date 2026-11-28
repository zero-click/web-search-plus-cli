import asyncio
import json
import time

import httpx
import pytest

from web_search_plus.engine import Engine, Search
from web_search_plus.errors import Failure
from web_search_plus.settings import load_settings


def settings(tmp_path, **kwargs):
    return load_settings(environ={"HOME": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path),
                                  **kwargs})


def run(handler, config, *, budget=1, request_timeout=0.2, retries=0, **search):
    async def execute():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await Engine(config, client).search(
                Search("query", **search), budget=budget, request_timeout=request_timeout,
                retries=retries,
            )
    return asyncio.run(execute())


def test_auto_fallback_and_normalization(tmp_path):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if "brave" in req.url.host:
            assert req.headers["x-subscription-token"] == "brave-fixture"
            return httpx.Response(401, text="private-demo-token")
        assert req.headers["x-api-key"] == "private-demo-token"
        assert json.loads(req.content)["tbs"] == "qdr:w"
        return httpx.Response(200, json={"organic": [
            {"title": "One", "link": "https://docs.example.com/page", "date": "yesterday"},
            {"title": "Wrong host", "link": "https://notexample.com/page"},
        ]})

    config = settings(tmp_path, BRAVE_API_KEY="brave-fixture", SERPER_API_KEY="private-demo-token")
    output = run(handler, config, time_range="week", include_domains=("example.com",))
    assert calls == ["api.search.brave.com", "google.serper.dev"]
    assert output["provider"] == "serper"
    assert output["attempts"][0]["code"] == "authentication_failed"
    assert output["results"] == [{"url": "https://docs.example.com/page", "provider": "serper",
                                  "title": "One", "date": "yesterday"}]
    assert "private-demo-token" not in json.dumps(output)


@pytest.mark.parametrize(("status", "code"), [
    (401, "authentication_failed"), (402, "quota_exhausted"),
    (429, "rate_limited"), (503, "upstream_failure"), (404, "upstream_failure"),
])
def test_manual_exit_classes_and_no_fallback(tmp_path, status, code):
    def handler(request):
        assert request.url.host == "api.search.brave.com"
        return httpx.Response(status, text="private-demo-token")

    config = settings(tmp_path, BRAVE_API_KEY="brave-fixture", SERPER_API_KEY="serper-fixture")
    with pytest.raises(Failure) as exc:
        run(handler, config, provider="brave")
    assert exc.value.code == code
    assert "private-demo-token" not in str(exc.value)


def test_empty_survives_subsequent_failure(tmp_path):
    def handler(request):
        if request.url.host == "api.search.brave.com":
            return httpx.Response(200, json={"web": {"results": []}})
        raise httpx.ConnectError("private-demo-token")

    output = run(handler, settings(tmp_path, BRAVE_API_KEY="brave-fixture",
                                   SERPER_API_KEY="serper-fixture"), provider="brave", fallback=True)
    assert output["results"] == []
    assert output["provider"] == "brave"
    assert output["attempts"][1]["code"] == "network_failure"


def test_deadline_cancels_fallback(tmp_path):
    async def handler(request):
        await asyncio.sleep(3)
        return httpx.Response(200, json={})

    started = time.monotonic()
    with pytest.raises(Failure) as exc:
        run(handler, settings(tmp_path, BRAVE_API_KEY="brave-fixture", SERPER_API_KEY="serper-fixture"),
            budget=0.12, request_timeout=0.1, retries=1)
    assert time.monotonic() - started < 0.7
    assert exc.value.code == "budget_exhausted"


def test_cache_scope_and_timestamp(tmp_path):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        return httpx.Response(200, json={"organic": [{"link": "https://example.com"}]})

    config = settings(tmp_path, SERPER_API_KEY="first-fixture")
    first = run(handler, config)
    second = run(handler, config)
    third = run(handler, settings(tmp_path, SERPER_API_KEY="second-fixture"))
    assert len(calls) == 2 and second["cached"] and not third["cached"]
    assert first["retrieved_at"] == second["retrieved_at"]


def test_research_merges_source_providers_and_keeps_partial_results(tmp_path):
    calls = []

    def handler(request):
        host = request.url.host
        calls.append(host)
        if "brave" in host:
            return httpx.Response(200, json={"web": {"results": [
                {"url": "https://example.com/brave"}, {"url": "https://example.com/shared"},
            ]}})
        if "serper" in host:
            return httpx.Response(200, json={"organic": [
                {"link": "https://example.com/shared"}, {"link": "https://example.com/serper"},
            ]})
        return httpx.Response(503)

    config = settings(tmp_path, BRAVE_API_KEY="brave-fixture", SERPER_API_KEY="serper-fixture",
                      EXA_API_KEY="exa-fixture")
    output = run(handler, config, research=True, count=3)
    assert output["provider"] is None
    assert output["providers"] == ["brave", "serper"]
    assert [item["provider"] for item in output["results"]] == ["brave", "serper", "serper"]
    assert any(attempt["code"] == "upstream_failure" for attempt in output["attempts"])
    assert len(calls) == 3


@pytest.mark.parametrize("provider,setting,host,body,expected", [
    ("brave", "BRAVE_API_KEY", "api.search.brave.com", {"web": {"results": [{
        "url": "https://example.com", "description": "Brief", "extra_snippets": ["Extra"],
        "age": "yesterday", "page_age": "2026-11-01T00:00:00Z",
    }]}}, {"snippet": "Brief ... Extra", "date": "yesterday",
           "published_at": "2026-11-01T00:00:00Z"}),
    ("exa", "EXA_API_KEY", "api.exa.ai", {"results": [{
        "url": "https://example.com", "title": "Title", "text": "Page",
        "highlights": ["One", "Two"], "publishedDate": "2026-11-01",
    }]}, {"title": "Title", "content": "Page", "snippet": "One ... Two",
          "published_at": "2026-11-01"}),
    ("tavily", "TAVILY_API_KEY", "api.tavily.com", {"results": [{
        "url": "https://example.com", "content": "Snippet", "raw_content": "Body",
        "published_date": "2026-11-01",
    }]}, {"snippet": "Snippet", "content": "Body", "published_at": "2026-11-01"}),
])
def test_search_adapter_preserves_source_fields(tmp_path, provider, setting, host, body, expected):
    def handler(request):
        assert request.url.host == host
        if provider == "brave":
            assert request.url.params["freshness"] == "pw"
        elif provider == "exa":
            payload = json.loads(request.content)
            assert payload["startPublishedDate"] < payload["endPublishedDate"]
            assert payload["includeDomains"] == ["example.com"]
            assert payload["contents"]["highlights"] is True
        else:
            payload = json.loads(request.content)
            assert payload["time_range"] == "week" and not payload["include_answer"]
            assert payload["include_domains"] == ["example.com"]
        return httpx.Response(200, json=body)

    output = run(handler, settings(tmp_path, **{setting: "test-fixture"}), provider=provider,
                 time_range="week", include_domains=("example.com",))
    assert output["results"] == [{"url": "https://example.com", "provider": provider, **expected}]


def test_transient_retry_is_bounded_and_does_not_retry_quota(tmp_path):
    codes = iter([503, 429])

    def handler(request):
        return httpx.Response(next(codes), text="quota exceeded")

    config = settings(tmp_path, SERPER_API_KEY="serper-fixture")
    with pytest.raises(Failure) as exc:
        run(handler, config, provider="serper", retries=2)
    assert exc.value.code == "rate_limited"


def test_http_error_payloads_are_sanitized_and_report_quota(tmp_path):
    def handler(request):
        return httpx.Response(400, json={"message": "No credits left private-test-fixture"})

    config = settings(tmp_path, SERPER_API_KEY="private-test-fixture")
    with pytest.raises(Failure) as exc:
        run(handler, config)
    assert exc.value.code == "quota_exhausted"
    assert "private-test-fixture" not in json.dumps(exc.value.as_dict())


def test_bad_provider_json_is_failure(tmp_path):
    config = settings(tmp_path, SERPER_API_KEY="test-fixture")
    with pytest.raises(Failure) as exc:
        run(lambda _: httpx.Response(200, text="invalid JSON"), config)
    assert exc.value.code == "upstream_failure"


def test_serper_unwraps_classic_google_links_and_drops_opaque_ones(tmp_path):
    def handler(request):
        return httpx.Response(200, json={"organic": [
            {"link": "https://www.google.co.uk/goto?url=opaque"},
            {"link": "https://www.google.com/url?q=https%3A%2F%2Fexample.com%2Fgood"},
            {"link": "https://example.com/goto?url=regular"},
        ]})

    output = run(handler, settings(tmp_path, SERPER_API_KEY="fixture-key"))
    assert [row["url"] for row in output["results"]] == [
        "https://example.com/good", "https://example.com/goto?url=regular",
    ]


def test_firecrawl_search_wire_result_and_hour_filter(tmp_path):
    def handler(request):
        assert str(request.url) == "https://api.firecrawl.dev/v2/search"
        assert request.headers["authorization"] == "Bearer firecrawl-fixture"
        body = json.loads(request.content)
        assert body["tbs"] == "qdr:h"
        assert body["query"] == "query (site:example.com) -site:private.example.com"
        assert body["sources"] == ["web"] and body["limit"] == 5
        assert "scrapeOptions" not in body
        return httpx.Response(200, json={"success": True, "data": {"web": [
            {"url": "https://example.com", "title": "Title", "description": "Brief"},
            {"url": "https://private.example.com"},
        ]}})

    config = settings(tmp_path, FIRECRAWL_API_KEY="firecrawl-fixture")
    result = run(handler, config, time_range="hour", include_domains=("example.com",),
                 exclude_domains=("private.example.com",))
    assert result["provider"] == "firecrawl"
    assert result["results"] == [{"url": "https://example.com", "provider": "firecrawl",
                                  "title": "Title", "snippet": "Brief"}]
