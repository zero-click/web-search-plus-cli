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
    ["search", "query", "--count", "2.0"], ["search", "query", "--retries", "1.0"],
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


@pytest.mark.parametrize(("args", "option"), [
    (["--help"], "--install-completion"), (["search", "-h"], "--include-domain"),
    (["extract", "--help"], "--request-timeout"),
])
def test_typer_help_is_available_without_configuration(args, option, monkeypatch, capsys):
    from web_search_plus import cli

    def unexpected_load(**kwargs):
        pytest.fail("Help must not load local settings")

    monkeypatch.setattr(cli, "load_settings", unexpected_load)
    assert main(args) == 0
    result = capsys.readouterr()
    assert "Usage" in result.out and option in result.out
    assert result.err == ""


def test_invalid_argument_does_not_echo_supplied_text(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["search", "query", "--provider", "sensitive-input-fixture"])
    assert exc.value.code == 2
    result = capsys.readouterr()
    assert not result.out and "sensitive-input-fixture" not in result.err
    assert json.loads(result.err.splitlines()[-1])["error"]["code"] == "invalid_input"


def test_subcommand_configuration_flags_override_global_flags(tmp_path, capsys):
    config = tmp_path / "valid.toml"
    config.write_text("count = 2\n")
    dotenv = tmp_path / "local.env"
    dotenv.write_text("EXA_API_KEY=cli-env-fixture\n")
    assert main(["--config", str(tmp_path / "missing"), "--env-file", str(tmp_path / "missing-env"),
                 "doctor", "--config", str(config), "--env-file", str(dotenv)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["config_loaded"] and report["search_ready"]


def test_repeated_domains_and_dash_prefixed_query(monkeypatch, capsys):
    from web_search_plus.engine import Engine

    async def search(self, request, **limits):
        assert request.query == "-docs"
        assert request.provider == "exa"
        assert request.include_domains == ("docs.python.org", "example.com")
        assert request.exclude_domains == ("internal.example.com",)
        assert request.time_range == "week" and not request.cache and request.fallback
        assert limits == {"budget": 2.0, "request_timeout": None, "retries": 0}
        return {"results": []}

    monkeypatch.setattr(Engine, "search", search)
    assert main(["search", "--provider", "exa", "--include-domain", "DOCS.PYTHON.ORG",
                 "--include-domain", "example.com", "--exclude-domain", "internal.example.com",
                 "--time-range", "week", "--no-cache", "--fallback", "--budget", "2",
                 "--retries", "0", "--", "-docs"]) == 0
    result = capsys.readouterr()
    assert json.loads(result.out) == {"results": []} and result.err == ""
