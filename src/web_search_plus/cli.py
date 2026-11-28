"""Console interface for local agents."""

import argparse
import asyncio
import json
import socket
import sys
from threading import Thread
from contextlib import contextmanager

import httpx

from .engine import Engine
from .errors import Failure
from .providers import PROVIDER_RANGES, TIME_RANGES, Search
from .settings import EXTRACT_ORDER, KEYS, LIMITS, SEARCH_ORDER, load_settings, number
from .urls import domain, http_url


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's original message can include arbitrary input, including pasted secrets.
        self.print_usage(sys.stderr)
        self.exit(2, json.dumps(Failure("invalid_input").as_dict()) + "\n")


def _numeric(name):
    def parse(value):
        try:
            return number(name, value)
        except (ValueError, OverflowError):
            lower, upper, _ = LIMITS[name]
            raise argparse.ArgumentTypeError(f"Expected a number from {lower} to {upper}.") from None
    return parse


def _paths(parser):
    parser.add_argument("--config", default=argparse.SUPPRESS, help="Read this TOML file")
    parser.add_argument("--env-file", default=argparse.SUPPRESS, help="Read keys from this dotenv file")


def _parse_args(argv):
    parser = Parser(prog="web-search-plus", description="Search the web or extract a public page.")
    _paths(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("search", help="Search for source URLs")
    extract = commands.add_parser("extract", help="Extract content from one public URL")
    for child in (search, extract):
        _paths(child)
        choices = SEARCH_ORDER if child is search else EXTRACT_ORDER
        child.add_argument("--provider", choices=("auto", *choices), default="auto")
        child.add_argument("--fallback", action="store_true",
                           help="Allow fallback when a provider is explicitly requested")
        child.add_argument("--budget", type=_numeric("budget"), help="Total time limit in seconds")
        child.add_argument("--request-timeout", type=_numeric("request_timeout"),
                           help="Per-request time limit in seconds")
        child.add_argument("--retries", type=_numeric("retries"),
                           help="Retries after transient failures, per provider")
        child.add_argument("--no-cache", action="store_true", help="Bypass local cache")
        child.add_argument("--format", choices=("json", "markdown"), default="json")
    search.add_argument("query")
    search.add_argument("--research", action="store_true",
                        help="Combine results from configured providers within the total budget")
    search.add_argument("--count", type=_numeric("count"), help="Maximum results, 1–20")
    search.add_argument("--time-range", choices=TIME_RANGES)
    search.add_argument("--include-domain", action="append", type=_domain, default=[])
    search.add_argument("--exclude-domain", action="append", type=_domain, default=[])
    extract.add_argument("url")
    _paths(commands.add_parser("doctor", help="Check local configuration offline"))
    _paths(commands.add_parser("providers", help="List supported providers"))
    args = parser.parse_args(argv)
    if args.command == "search" and not 1 <= len(args.query.strip()) <= 1000:
        parser.error("query")
    if args.command == "extract" and http_url(args.url) is None:
        parser.error("URL")
    return args


def _domain(value):
    try:
        return domain(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Expected a domain such as example.org.") from None


def _providers(settings):
    return [
        {"provider": name, "search": name in SEARCH_ORDER, "extract": name in EXTRACT_ORDER,
         "configured": name == "direct" or name in settings.credentials,
         "setting": KEYS.get(name), "time_ranges": list(PROVIDER_RANGES.get(name, ())),
         "auto_search": name in settings.search_order, "auto_extract": name in settings.extract_order}
        for name in (*SEARCH_ORDER, "direct")
    ]


async def _execute(args, settings):
    # A client with environment proxies disabled keeps direct requests pinned to validated IPs.
    async with httpx.AsyncClient(trust_env=False) as client:
        engine = Engine(settings, client)
        limits = {"budget": args.budget, "request_timeout": args.request_timeout,
                  "retries": args.retries}
        if args.command == "search":
            request = Search(
                args.query, args.provider, args.count or settings.count, args.time_range,
                tuple(args.include_domain), tuple(args.exclude_domain), args.fallback,
                not args.no_cache, args.research,
            )
            return await engine.search(request, **limits)
        return await engine.extract(args.url, provider=args.provider, fallback=args.fallback,
                                    cache=not args.no_cache, **limits)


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


def main(argv=None):
    args = _parse_args(argv)
    try:
        settings = load_settings(config=getattr(args, "config", None),
                                 env_file=getattr(args, "env_file", None))
        if args.command in {"providers", "doctor"}:
            providers = _providers(settings)
            result = {"schema_version": 1, "providers": providers}
            if args.command == "doctor":
                result.update(mode="offline", config_loaded=settings.config_loaded,
                              search_ready=any(p["configured"] and p["auto_search"] for p in providers),
                              extract_ready=any(p["configured"] and p["auto_extract"] for p in providers))
        else:
            with _loop() as loop:
                result = loop.run_until_complete(_execute(args, settings))
    except Failure as error:
        print(json.dumps(error.as_dict(), ensure_ascii=False), file=sys.stderr)
        return error.exit_code
    if getattr(args, "format", "json") == "markdown":
        print(_markdown(result))
    else:
        print(json.dumps(result, indent=2))
    return 0
