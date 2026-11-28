import asyncio
import json
import socket

import httpx
import pytest

from web_search_plus.engine import Engine
from web_search_plus.errors import Failure
from web_search_plus.settings import load_settings


def run(tmp_path, handler, url="https://example.com/start", **options):
    config = load_settings(environ={
        "HOME": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path),
        "TAVILY_API_KEY": "tavily-fixture", "SERPER_API_KEY": "serper-fixture",
        "FIRECRAWL_API_KEY": "firecrawl-fixture",
    })

    async def execute():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await Engine(config, client).extract(url, cache=False, retries=0, **options)
    return asyncio.run(execute())


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    async def resolver(self, host, port, **kwargs):
        address = "192.168.10.5" if host == "internal.test" else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", resolver)


def test_direct_pins_address_and_keeps_tls_host(tmp_path):
    seen = []

    def handler(req):
        assert req.url.host == "93.184.216.34"
        assert req.headers["host"] == "example.com"
        assert req.extensions["sni_hostname"] == "example.com"
        seen.append(req.url.path)
        if req.url.path == "/start":
            return httpx.Response(302, headers={"location": "/article"})
        return httpx.Response(200, headers={"content-type": "text/html;charset=utf-8"}, content=
            "<html><head><title>文章</title><meta name='description' content='Summary'>"
            "<meta property='article:published_time' content='2026-04-01'></head>"
            "<body><nav>Navigation</nav><main><p>正文</p></main></body></html>".encode())

    output = run(tmp_path, handler, provider="direct")
    assert seen == ["/start", "/article"]
    assert output["results"] == [{"url": "https://example.com/article", "provider": "direct",
                                  "content": "正文", "title": "文章",
                                  "description": "Summary", "published_at": "2026-04-01"}]


def test_redirect_rechecks_destination_and_stops(tmp_path):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        return httpx.Response(302, headers={"location": "http://internal.test/page"})

    with pytest.raises(Failure) as exc:
        run(tmp_path, handler)
    assert exc.value.code == "source_unsafe"
    assert len(calls) == 1


def test_managed_extraction_fallback(tmp_path):
    def handler(req):
        if req.url.host == "93.184.216.34":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
        if req.url.host == "scrape.serper.dev":
            assert json.loads(req.content)["includeMarkdown"]
            return httpx.Response(502)
        assert req.headers["authorization"] == "Bearer tavily-fixture"
        assert json.loads(req.content)["urls"] == ["https://example.com/start"]
        return httpx.Response(200, json={"results": [
            {"url": "https://example.com/final", "raw_content": "Extracted"},
        ]})

    output = run(tmp_path, handler)
    assert [attempt["code"] for attempt in output["attempts"]] == [
        "source_unavailable", "upstream_failure", "success",
    ]
    assert output["results"][0] == {"url": "https://example.com/final", "content": "Extracted",
                                    "provider": "tavily"}


def test_definitive_missing_source_does_not_spend_on_fallback(tmp_path):
    def handler(req):
        assert req.url.host == "93.184.216.34"
        return httpx.Response(404)

    with pytest.raises(Failure) as exc:
        run(tmp_path, handler)
    assert exc.value.code == "source_not_found"
    assert exc.value.http_status == 404


def test_managed_serper_prefers_markdown_and_keeps_title(tmp_path):
    def handler(req):
        assert req.url.host == "scrape.serper.dev"
        assert json.loads(req.content) == {
            "url": "https://example.com/start", "includeMarkdown": True,
        }
        return httpx.Response(200, json={"text": "raw", "markdown": "# Heading",
                                         "metadata": {"title": "Title"}})

    output = run(tmp_path, handler, url="https://example.com/start#fragment", provider="serper")
    assert output["results"][0]["title"] == "Title"
    assert output["results"][0]["content"] == "# Heading"
    assert output["requested_url"].endswith("#fragment")


def test_managed_tavily_classifies_missing_source(tmp_path):
    def handler(req):
        return httpx.Response(200, json={"results": [], "failed_results": [
            {"url": "https://example.com/start", "error": "HTTP 410"},
        ]})

    with pytest.raises(Failure) as exc:
        run(tmp_path, handler, provider="tavily")
    assert exc.value.code == "source_not_found"


def test_direct_keeps_text_in_generic_sibling(tmp_path):
    def handler(req):
        return httpx.Response(200, headers={"content-type": "text/html"},
                              content=b"<body><h1>Heading</h1><div>Useful text</div></body>")

    page = run(tmp_path, handler, provider="direct")["results"][0]
    assert page["content"] == "Heading\n\nUseful text"


def test_firecrawl_extract_preserves_markdown_and_final_source(tmp_path):
    def handler(req):
        assert str(req.url) == "https://api.firecrawl.dev/v2/scrape"
        assert req.headers["authorization"] == "Bearer firecrawl-fixture"
        body = json.loads(req.content)
        assert body["url"] == "https://example.com/start"
        assert body["formats"] == ["markdown"] and body["onlyMainContent"] is True
        return httpx.Response(200, json={"success": True, "data": {
            "markdown": "# Article", "metadata": {"sourceURL": "https://example.com/start",
                "url": "https://example.com/final", "statusCode": 200, "title": "Article",
                "description": "Brief", "publishedTime": "2026-11-01"},
        }})

    output = run(tmp_path, handler, provider="firecrawl")
    assert output["results"] == [{"provider": "firecrawl", "url": "https://example.com/final",
                                  "content": "# Article", "title": "Article",
                                  "description": "Brief", "published_at": "2026-11-01"}]


@pytest.mark.parametrize("status,code", [(404, "source_not_found"), ("403", "source_unavailable")])
def test_firecrawl_excludes_target_error_pages(tmp_path, status, code):
    def handler(req):
        return httpx.Response(200, json={"success": True, "data": {
            "markdown": "Error page", "metadata": {"statusCode": status},
        }})

    with pytest.raises(Failure) as exc:
        run(tmp_path, handler, provider="firecrawl")
    assert exc.value.code == code
    assert exc.value.http_status == int(status)


@pytest.mark.parametrize(("status", "api_code", "expected"), [
    (403, "UNSUPPORTED_SITE", "source_unavailable"),
    (403, "INVALID_API_KEY", "authentication_failed"),
    (408, "SCRAPE_TIMEOUT", "network_failure"),
])
def test_firecrawl_distinguishes_target_errors_from_authentication(
    tmp_path, status, api_code, expected,
):
    def handler(req):
        return httpx.Response(status, json={"code": api_code, "error": "private-fixture"})

    with pytest.raises(Failure) as exc:
        run(tmp_path, handler, provider="firecrawl")
    assert exc.value.code == expected
    assert "private-fixture" not in json.dumps(exc.value.as_dict())
