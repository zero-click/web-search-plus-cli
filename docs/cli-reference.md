# CLI reference

[English quick start](../README.md) · [中文快速上手](../README.zh-CN.md)

## Install from source

The Python CLI requires Python 3.11 or later. From the repository root, install it into a virtual environment.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
source .venv/bin/activate
```

The `npx` installer uses `uv` to install the CLI into an isolated environment and adds the [Agent Skill](../skills/web-search-plus/SKILL.md) for Pi and Codex. If the executable directory is missing from `PATH`, call the installed executable by its full path. The default on macOS and Linux is `~/.local/bin/web-search-plus`.

## Providers and credentials

| Provider | Search | Extract | Setting |
| --- | --- | --- | --- |
| `brave` | Yes | | `BRAVE_API_KEY` |
| `serper` | Yes | Yes | `SERPER_API_KEY` |
| `exa` | Yes | | `EXA_API_KEY` |
| `tavily` | Yes | Yes | `TAVILY_API_KEY` |
| `searxng` | Yes | | `SEARXNG_INSTANCE_URL` or TOML `searxng_url` |
| `firecrawl` | Yes | Yes | `FIRECRAWL_API_KEY` |
| `direct` | | Yes | None needed |

Search needs at least one configured provider. Enable JSON output in `search.formats` for SearXNG. Requests to hosted services may count against account quotas. [SearXNG Search API](https://docs.searxng.org/dev/search_api.html)

The `npx` installer creates blank configuration files in `~/.config/web-search-plus-cli/` and preserves existing files. For a source-only installation, copy the [TOML template](../config.example.toml) to `config.toml` and the [credentials template](../.env.example) to `providers.env` in that directory. Keep API keys in the local credentials file or in the process environment.

- The CLI selects the TOML file using `--config`, then `WEB_SEARCH_PLUS_CONFIG`, then the default path. TOML configures route order, result limits, timeouts, retries, and cache settings. You can still select a provider explicitly if it is omitted from the automatic order.
- Select the credentials file with `--env-file` or `WEB_SEARCH_PLUS_ENV_FILE`. The option takes precedence. A process environment variable overrides the matching field in the file, even when the variable is empty. The CLI reads values literally and supports quoted values and the `export` prefix.
- For numeric settings, the precedence is CLI options, environment variables such as `WEB_SEARCH_PLUS_COUNT`, TOML, then built-in defaults. The CLI uses its own configuration and cache without a Hermes runtime dependency.

## Search and extraction

```sh
web-search-plus search "Python release notes" --provider brave --fallback \
  --time-range month --include-domain python.org --exclude-domain discuss.python.org
web-search-plus search "SQLite WAL" --research --count 8 --budget 25
web-search-plus extract "https://example.com" --provider direct --format markdown
web-search-plus --config /path/to/config.toml providers
```

- `auto` tries configured providers in order until one returns results. If later attempts fail, an earlier successful search with zero results can still be returned. Explicit providers fall back only with `--fallback`. A missing page or unsafe address ends extraction fallback.
- `--count` accepts 1–20. Repeat `--include-domain` and `--exclude-domain` as needed. Filters match bare hostnames and their subdomains. Filtering and deduplication can reduce the number of results.
- `--time-range` accepts `hour`, `day`, `week`, `month`, and `year`. Serper, Exa, and Firecrawl support `hour`. Run `providers` for provider-specific ranges.
- `--budget` accepts 0.1–120 seconds and covers DNS, redirects, retries, and fallback. `--request-timeout` accepts 0.1–60 seconds per request. `--retries` accepts 0–2 for transient network errors and some 5xx responses. A request already sent may count against quota.
- `--research` queries configured providers in route order within the shared budget. It interleaves and deduplicates results, preserves partial successes, and may use more than one account's quota.

The SQLite cache keeps up to 256 entries, applies a TTL, and separates providers and accounts or instances. It stores result URLs and page text. The directory is `web-search-plus-cli/` under an absolute `XDG_CACHE_HOME`, or under `~/Library/Caches` on macOS and `~/.cache` elsewhere. Use `--no-cache` for one call or set `cache_ttl = 0` to disable caching.

## Output protocol

On success, `search` and `extract` write one JSON object to stdout by default. Use `--format markdown` for human-readable output.

```json
{
  "schema_version": 1,
  "operation": "search",
  "provider": "searxng",
  "query": "Example Domain",
  "retrieved_at": "2026-11-28T09:00:00+00:00",
  "cached": false,
  "results": [
    {"provider": "searxng", "url": "https://example.com/", "title": "Example Domain"}
  ],
  "attempts": [
    {"provider": "brave", "code": "configuration_missing"},
    {"provider": "searxng", "code": "success"}
  ]
}
```

Extraction uses `requested_url` in place of `query` and returns one page in `results`. Each result includes the source URL and actual provider. Other fields can include `title`, `snippet`, `content`, `description`, `author`, `engine`, and a provider date in `published_at` or `date`. Provider dates retain their source format and meaning. `retrieved_at` is the UTC retrieval time and stays the same on cache hits.

Research adds `mode: "research"` and `providers`. The top-level `provider` is `null` if multiple providers succeed. Each result includes its own `provider`, `retrieved_at`, and `cached`. The top-level retrieval time is the latest successful retrieval, and top-level `cached` is true only if all successes came from the cache.

`providers` and `doctor` report configuration as JSON. `doctor` is offline and checks for the presence of configuration. A successful check exits with 0. `search_ready: false` indicates that no eligible automatic search provider is configured.

On failure, stdout is empty. Stderr reports `error.code`, `error.message`, and, when applicable, `required_env`, `attempts`, and `http_status`. Argument errors may also print usage.

| Exit | Meaning |
| --- | --- |
| 0 | Success, including `results: []` |
| 2 | Invalid input (`invalid_input`) |
| 3 | Missing or invalid configuration (`configuration_missing`, `configuration_invalid`) |
| 4 | Authentication or access failure (`authentication_failed`) |
| 5 | Quota exhausted or rate limited (`quota_exhausted`, `rate_limited`) |
| 6 | Network failure or budget exhausted (`network_failure`, `budget_exhausted`) |
| 7 | API rejection, server error, or invalid provider response (`upstream_failure`) |
| 8 | Unavailable, missing, or unsafe source (`source_unavailable`, `source_not_found`, `source_unsafe`) |

## Limits

- Direct extraction reads public static HTML and plain text, checks each redirect destination, and uses system DNS and a direct connection. It accepts up to 2 MiB per successful response and runs without JavaScript or a login session.
- Configured search providers receive the query. Hosted extractors receive the URL, including its query parameters, and handle their own fetch and redirects. Use `--provider direct` without `--fallback` to fetch only from your machine.
- Brave limits queries, including domain operators, to 600 characters and 75 words. Firecrawl limits queries to 500 characters. Serper skips opaque Google redirects that cannot be decoded locally.
- Python callers can use `web_search_plus.engine.Engine` and `web_search_plus.providers.Search` to obtain the same result objects. Supply a trusted `httpx.AsyncClient(trust_env=False)`. Use HTTP/1.1 and omit proxies and custom authentication for extraction.
