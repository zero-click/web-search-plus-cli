"""Load independent settings without changing process environment.

Placeholder recognition adapted from upstream. Copyright (c) 2026 Robby. MIT, see LICENSE.
"""

import math
import os
import re
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from dotenv.parser import parse_stream

from .errors import Failure
from .urls import http_url

KEYS = {
    "brave": "BRAVE_API_KEY",
    "serper": "SERPER_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "exa": "EXA_API_KEY",
    "searxng": "SEARXNG_INSTANCE_URL",
    "firecrawl": "FIRECRAWL_API_KEY",
}
SEARCH_ORDER = ("brave", "serper", "exa", "tavily", "searxng", "firecrawl")
EXTRACT_ORDER = ("direct", "serper", "tavily", "firecrawl")
_PLACEHOLDER = re.compile(
    r"^(?:\*+|<[^<>]*>|\{\{[^{}]*\}\}|\$\{[^{}]*\}|your[-_ ].*|.*[-_ ]here|x{3,}"
    r"|change[-_ ]?me|replace[-_ ]?me|placeholder|insert[-_ ].*|todo)$", re.IGNORECASE,
)
DEFAULTS = {"count": 5, "budget": 20.0, "request_timeout": 8.0, "retries": 1, "cache_ttl": 3600}
LIMITS = {
    "count": (1, 20, int),
    "budget": (0.1, 120, float),
    "request_timeout": (0.1, 60, float),
    "retries": (0, 2, int),
    "cache_ttl": (0, 604800, int),
}


@dataclass(frozen=True)
class Settings:
    config_path: Path
    config_loaded: bool
    cache_dir: Path
    credentials: Mapping[str, str] = field(repr=False)
    search_order: tuple[str, ...]
    extract_order: tuple[str, ...]
    count: int
    budget: float
    request_timeout: float
    retries: int
    cache_ttl: int


def number(name: str, value: object) -> int | float:
    lower, upper, kind = LIMITS[name]
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise ValueError
    if kind is int and isinstance(value, float):
        raise ValueError
    parsed = kind(value)
    if not math.isfinite(parsed) or not lower <= parsed <= upper:
        raise ValueError
    return parsed


def _read_config(path: Path, explicit: bool) -> tuple[dict, bool]:
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream), True
    except FileNotFoundError:
        if not explicit:
            return {}, False
    except (OSError, UnicodeError, ValueError):
        pass
    raise Failure("configuration_invalid") from None


def _read_dotenv(path: str | Path | None) -> dict[str, str]:
    if path is None:
        return {}
    try:
        with Path(path).expanduser().open(encoding="utf-8-sig") as stream:
            values = {}
            for binding in parse_stream(stream):
                if binding.error:
                    raise ValueError
                if binding.key in KEYS.values() and binding.value is not None:
                    values[binding.key] = binding.value
            return values
    except (OSError, UnicodeError, ValueError, RuntimeError):
        raise Failure("configuration_invalid") from None


def _order(config: dict, name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    order = config.get(name, list(default))
    if (not isinstance(order, list) or not order
            or any(not isinstance(value, str) or value not in default for value in order)
            or len(set(order)) != len(order)):
        raise ValueError
    return tuple(order)


def _credentials(environ: Mapping[str, str], dotenv: dict, config: dict) -> dict[str, str]:
    values = {}
    for provider, variable in KEYS.items():
        value = environ.get(variable, dotenv.get(variable, "")).strip()
        if provider == "searxng" and variable not in environ and variable not in dotenv:
            value = config.get("searxng_url", "")
        if not isinstance(value, str):
            raise ValueError
        if not value or _PLACEHOLDER.fullmatch(value):
            continue
        if provider == "searxng":
            parts = http_url(value)
            if not parts or parts.query or parts.fragment:
                raise ValueError
        elif any(not 33 <= ord(char) <= 126 for char in value):
            raise ValueError
        values[provider] = value
    return values


def load_settings(
    *, config: str | Path | None = None, env_file: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    env = os.environ if environ is None else environ
    home = Path(env["HOME"]) if env.get("HOME") else Path.home()
    explicit_config = config if config is not None else env.get("WEB_SEARCH_PLUS_CONFIG") or None
    default_cache = home / ("Library/Caches" if sys.platform == "darwin" else ".cache")
    xdg_cache = env.get("XDG_CACHE_HOME")
    if xdg_cache and Path(xdg_cache).is_absolute():
        default_cache = Path(xdg_cache)
    try:
        path = (Path(explicit_config).expanduser() if explicit_config is not None
                else home / ".config/web-search-plus-cli/config.toml")
        data, loaded = _read_config(path, explicit_config is not None)
        dotenv = _read_dotenv(env_file if env_file is not None
                              else env.get("WEB_SEARCH_PLUS_ENV_FILE") or None)
        if data.keys() - DEFAULTS.keys() - {"search_order", "extract_order", "searxng_url"}:
            raise ValueError
        options = {name: number(name, env.get("WEB_SEARCH_PLUS_" + name.upper(),
                                              data.get(name, value)))
                   for name, value in DEFAULTS.items()}
        return Settings(
            config_path=path, config_loaded=loaded, cache_dir=default_cache / "web-search-plus-cli",
            credentials=MappingProxyType(_credentials(env, dotenv, data)),
            search_order=_order(data, "search_order", SEARCH_ORDER),
            extract_order=_order(data, "extract_order", EXTRACT_ORDER),
            **options,
        )
    except (ValueError, RuntimeError, OverflowError):
        raise Failure("configuration_invalid") from None
