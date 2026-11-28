import json

import pytest

from web_search_plus.cli import main
from web_search_plus.settings import load_settings


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("XDG_CACHE_HOME", "WEB_SEARCH_PLUS_CONFIG", "WEB_SEARCH_PLUS_ENV_FILE",
                 "BRAVE_API_KEY", "SERPER_API_KEY", "TAVILY_API_KEY", "EXA_API_KEY",
                 "SEARXNG_INSTANCE_URL", "FIRECRAWL_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("args", [
    ["search", " "], ["search", "query", "--count", "21"],
    ["search", "query", "--provider", "unknown"],
    ["search", "query", "--include-domain", "https://example.org/"],
    ["search", "query", "--budget", "nan"], ["extract", "file:///etc/passwd"],
])
def test_invalid_args(args, capsys):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert capsys.readouterr().out == ""


def test_settings_priority_and_explicit_dotenv(tmp_path):
    default = tmp_path / ".config/web-search-plus-cli/config.toml"
    default.parent.mkdir(parents=True)
    default.write_text("count = 2\n")
    alternate = tmp_path / "alternate.toml"
    alternate.write_text("count = 8\n")
    explicit = tmp_path / "explicit.toml"
    explicit.write_text("count = 10\n")
    dotenv = tmp_path / ".env"
    dotenv.write_text("BRAVE_API_KEY=dotenv-fixture\nSERPER_API_KEY='serper-fixture'\n")
    env = {"HOME": str(tmp_path), "WEB_SEARCH_PLUS_CONFIG": str(alternate),
           "BRAVE_API_KEY": "env-fixture"}
    assert load_settings(environ={"HOME": str(tmp_path)}).count == 2
    assert load_settings(environ=env).count == 8
    assert "serper" not in load_settings(environ=env).credentials
    settings = load_settings(config=explicit, env_file=dotenv, environ=env)
    assert settings.count == 10
    assert settings.credentials == {"brave": "env-fixture", "serper": "serper-fixture"}
    assert "env-fixture" not in repr(settings)


def test_missing_and_diagnostics(capsys, monkeypatch):
    assert main(["search", "python", "--provider", "brave"]) == 3
    result = capsys.readouterr()
    assert not result.out and "BRAVE_API_KEY" in result.err
    assert json.loads(result.err)["error"]["code"] == "configuration_missing"
    monkeypatch.setenv("BRAVE_API_KEY", "private-demo-token")
    assert main(["doctor"]) == 0
    result = capsys.readouterr()
    report = json.loads(result.out)
    assert report["search_ready"] and report["mode"] == "offline"
    assert "private-demo-token" not in result.out + result.err


def test_stdout_empty_on_invalid_config(tmp_path, capsys):
    config = tmp_path / "bad.toml"
    config.write_text("api_key = 'private-demo-token'\n")
    assert main(["doctor", "--config", str(config)]) == 3
    result = capsys.readouterr()
    assert result.out == ""
    assert "private-demo-token" not in result.err


@pytest.mark.parametrize(("error", "exit_code"), [
    ("authentication_failed", 4), ("quota_exhausted", 5), ("rate_limited", 5),
    ("network_failure", 6), ("budget_exhausted", 6), ("upstream_failure", 7),
    ("source_not_found", 8),
])
def test_failure_exit_code_contract(monkeypatch, capsys, error, exit_code):
    from web_search_plus import cli
    from web_search_plus.errors import Failure

    async def fail(args, settings):
        raise Failure(error)

    monkeypatch.setattr(cli, "_execute", fail)
    assert main(["search", "query"]) == exit_code
    result = capsys.readouterr()
    assert result.out == ""
    assert json.loads(result.err)["error"]["code"] == error


def test_numeric_environment_overrides_toml(tmp_path):
    config = tmp_path / "custom.toml"
    config.write_text("count = 2\nrequest_timeout = 10")
    settings = load_settings(config=config, environ={
        "HOME": str(tmp_path), "WEB_SEARCH_PLUS_COUNT": "7",
    })
    assert settings.count == 7
    assert settings.request_timeout == 10


def test_dns_resolver_can_be_cancelled(monkeypatch, capsys):
    from threading import Event

    from web_search_plus import cli

    entered = Event()
    release = Event()

    def resolver(*args):
        entered.set()
        release.wait(timeout=2)
        return []

    monkeypatch.setattr(cli.socket, "getaddrinfo", resolver)
    try:
        assert main(["extract", "https://example.com", "--provider", "direct",
                     "--budget", "0.1", "--retries", "0", "--no-cache"]) == 6
        assert entered.is_set() and not release.is_set()
        assert json.loads(capsys.readouterr().err)["error"]["code"] == "budget_exhausted"
    finally:
        release.set()
