"""Console interface for local agents."""

import asyncio
import json
import math
import socket
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from enum import Enum
from threading import Thread
from typing import Annotated

import httpx
import typer
from typer._click.exceptions import UsageError

from .engine import Engine
from .errors import Failure
from .providers import PROVIDER_RANGES, TIME_RANGES, Search
from .settings import EXTRACT_ORDER, KEYS, LIMITS, SEARCH_ORDER, Settings, load_settings, number
from .urls import domain, http_url

app = typer.Typer(
    help="Search the web or extract a public page.",
    context_settings={"help_option_names": ["-h", "--help"]},
    no_args_is_help=False,
    pretty_exceptions_enable=False,
)

SearchProvider = Enum("SearchProvider", {name: name for name in ("auto", *SEARCH_ORDER)}, type=str)
ExtractProvider = Enum("ExtractProvider", {name: name for name in ("auto", *EXTRACT_ORDER)}, type=str)
TimeRange = Enum("TimeRange", {name: name for name in TIME_RANGES}, type=str)


class OutputFormat(str, Enum):
    json = "json"
    markdown = "markdown"


def _query(value: str) -> str:
    if not 1 <= len(value.strip()) <= 1000:
        raise typer.BadParameter("Expected a search query of 1–1000 characters.")
    return value


def _url(value: str) -> str:
    if http_url(value) is None:
        raise typer.BadParameter("Expected a public HTTP(S) URL.")
    return value


def _domains(values: list[str] | None) -> list[str]:
    try:
        return [domain(value) for value in (values or ())]
    except ValueError:
        raise typer.BadParameter("Expected a domain such as example.org.") from None


def _finite(value: float | None) -> float | None:
    if value is not None and not math.isfinite(value):
        raise typer.BadParameter("Expected a finite time limit.")
    return value


def _integer(name: str) -> Callable[[str], int]:
    def parse(value: str) -> int:
        try:
            return int(number(name, value))
        except (ValueError, OverflowError):
            lower, upper, _ = LIMITS[name]
            raise typer.BadParameter(f"Expected an integer from {lower} to {upper}.") from None
    return parse


ConfigPath = Annotated[str | None, typer.Option(help="Read this TOML file.")]
EnvFile = Annotated[str | None, typer.Option(help="Read keys from this dotenv file.")]
Fallback = Annotated[bool, typer.Option("--fallback", help="Allow fallback to another provider.")]
Budget = Annotated[float | None, typer.Option(
    min=LIMITS["budget"][0], max=LIMITS["budget"][1], callback=_finite,
    help="Total time limit in seconds.",
)]
RequestTimeout = Annotated[float | None, typer.Option(
    min=LIMITS["request_timeout"][0], max=LIMITS["request_timeout"][1], callback=_finite,
    help="Per-request time limit in seconds.",
)]
Retries = Annotated[int | None, typer.Option(
    parser=_integer("retries"), help="Retries per provider (0–2).",
)]
NoCache = Annotated[bool, typer.Option("--no-cache", help="Bypass local cache.")]
Format = Annotated[OutputFormat, typer.Option("--format", help="Output format.")]
Count = Annotated[int | None, typer.Option(
    parser=_integer("count"), help="Maximum number of results (1–20).",
)]


@app.callback()
def configure(ctx: typer.Context, config: ConfigPath = None, env_file: EnvFile = None) -> None:
    ctx.obj = (config, env_file)


def _settings(ctx: typer.Context, config: str | None, env_file: str | None) -> Settings:
    global_config, global_env_file = ctx.obj
    return load_settings(
        config=global_config if config is None else config,
        env_file=global_env_file if env_file is None else env_file,
    )


@app.command()
def search(
    ctx: typer.Context,
    query: Annotated[str, typer.Argument(callback=_query)],
    provider: Annotated[SearchProvider, typer.Option(help="Search provider.")] = SearchProvider.auto,
    count: Count = None,
    time_range: Annotated[TimeRange | None, typer.Option(help="Result freshness.")] = None,
    include_domain: Annotated[list[str] | None, typer.Option(
        callback=_domains, help="Include this domain and its subdomains. Repeatable.",
    )] = None,
    exclude_domain: Annotated[list[str] | None, typer.Option(
        callback=_domains, help="Exclude this domain and its subdomains. Repeatable.",
    )] = None,
    research: Annotated[bool, typer.Option(
        "--research", help="Combine results from configured providers within the total budget.",
    )] = False,
    fallback: Fallback = False,
    budget: Budget = None,
    request_timeout: RequestTimeout = None,
    retries: Retries = None,
    no_cache: NoCache = False,
    output_format: Format = OutputFormat.json,
    config: ConfigPath = None,
    env_file: EnvFile = None,
) -> None:
    """Search for source URLs."""
    settings = _settings(ctx, config, env_file)
    request = Search(
        query=query, provider=provider.value, count=count or settings.count,
        time_range=time_range.value if time_range else None,
        include_domains=tuple(include_domain or ()), exclude_domains=tuple(exclude_domain or ()),
        fallback=fallback, cache=not no_cache, research=research,
    )
    _run(
        settings,
        lambda engine: engine.search(
            request, budget=budget, request_timeout=request_timeout, retries=retries,
        ),
        output_format,
    )


@app.command()
def extract(
    ctx: typer.Context,
    url: Annotated[str, typer.Argument(callback=_url)],
    provider: Annotated[ExtractProvider, typer.Option(help="Extraction provider.")] = ExtractProvider.auto,
    fallback: Fallback = False,
    budget: Budget = None,
    request_timeout: RequestTimeout = None,
    retries: Retries = None,
    no_cache: NoCache = False,
    output_format: Format = OutputFormat.json,
    config: ConfigPath = None,
    env_file: EnvFile = None,
) -> None:
    """Extract content from one public URL."""
    _run(
        _settings(ctx, config, env_file),
        lambda engine: engine.extract(
            url, provider=provider.value, fallback=fallback, cache=not no_cache, budget=budget,
            request_timeout=request_timeout, retries=retries,
        ),
        output_format,
    )


@app.command()
def providers(ctx: typer.Context, config: ConfigPath = None, env_file: EnvFile = None) -> None:
    """List supported providers."""
    _emit({"schema_version": 1, "providers": _providers(_settings(ctx, config, env_file))})


@app.command()
def doctor(ctx: typer.Context, config: ConfigPath = None, env_file: EnvFile = None) -> None:
    """Check local configuration offline."""
    settings = _settings(ctx, config, env_file)
    entries = _providers(settings)
    _emit({
        "schema_version": 1, "providers": entries, "mode": "offline",
        "config_loaded": settings.config_loaded,
        "search_ready": any(p["configured"] and p["auto_search"] for p in entries),
        "extract_ready": any(p["configured"] and p["auto_extract"] for p in entries),
    })


def _providers(settings: Settings) -> list[dict]:
    return [
        {"provider": name, "search": name in SEARCH_ORDER, "extract": name in EXTRACT_ORDER,
         "configured": name == "direct" or name in settings.credentials,
         "setting": KEYS.get(name), "time_ranges": list(PROVIDER_RANGES.get(name, ())),
         "auto_search": name in settings.search_order, "auto_extract": name in settings.extract_order}
        for name in (*SEARCH_ORDER, "direct")
    ]


Operation = Callable[[Engine], Awaitable[dict]]


async def _execute(operation: Operation, settings: Settings) -> dict:
    # Disable environment proxies so direct requests stay pinned to validated IPs.
    async with httpx.AsyncClient(trust_env=False) as client:
        return await operation(Engine(settings, client))


def _run(settings: Settings, operation: Operation, output_format: OutputFormat) -> None:
    with _loop() as loop:
        result = loop.run_until_complete(_execute(operation, settings))
    _emit(result, output_format)


def _emit(result: dict, output_format: OutputFormat = OutputFormat.json) -> None:
    typer.echo(_markdown(result) if output_format == OutputFormat.markdown
               else json.dumps(result, indent=2))


class _CommandLoop(asyncio.SelectorEventLoop):
    async def getaddrinfo(self, host, port, *, family=0, type=0, proto=0, flags=0):
        future = self.create_future()

        def resolve():
            try:
                addresses = socket.getaddrinfo(host, port, family, type, proto, flags)
                callback, value = future.set_result, addresses
            except (OSError, ValueError, UnicodeError) as error:
                callback, value = future.set_exception, error

            def deliver():
                if not future.done():
                    callback(value)

            try:
                self.call_soon_threadsafe(deliver)
            except RuntimeError:
                pass  # The command may finish before the system resolver returns.

        Thread(target=resolve, daemon=True, name="web-search-plus-dns").start()
        return await future


@contextmanager
def _loop():
    loop = _CommandLoop()
    try:
        yield loop
    finally:
        loop.close()


def _markdown(result):
    providers = ", ".join(result.get("providers") or [result["provider"]])
    lines = [f"Providers: {providers} · Retrieved: {result['retrieved_at']}"]
    if not result["results"]:
        lines.append("No results.")
    for item in result["results"]:
        lines.extend([f"### {item['title']}" if item.get("title") else "### Source", item["url"]])
        lines.extend(item[field] for field in ("snippet", "content") if field in item)
    return "\n\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    try:
        return app(args=argv, prog_name="web-search-plus", standalone_mode=False) or 0
    except UsageError as error:
        # Parser errors can contain pasted secrets. Emit usage and our own error code.
        if error.ctx is not None:
            typer.echo(error.ctx.get_usage(), err=True)
        failure = Failure("invalid_input")
        typer.echo(json.dumps(failure.as_dict()), err=True)
        raise SystemExit(failure.exit_code) from None
    except Failure as error:
        typer.echo(json.dumps(error.as_dict(), ensure_ascii=False), err=True)
        return error.exit_code
