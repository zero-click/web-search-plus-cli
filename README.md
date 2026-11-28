# Web Search Plus CLI

供 Pi、Codex 等可执行本地命令的 Agent 使用。一个命令提供多服务网页搜索、公开网页正文提取和可解析的 JSON 输出。

## 安装

### 使用 npx

安装器可从 GitHub 直接下载同一份项目包，并安装 Python CLI、Pi 和 Codex 的用户级 Skill。它同时创建空白配置模板，保留已有配置。需要 macOS 或 Linux、Node.js 22.20 或更新版本，以及带 `venv` 和 `ensurepip` 的 Python 3.11 或更新版本。

包含安装器的版本推送到 GitHub 后，可运行以下命令。私有仓库需要本机 Git 具备读取权限。

```sh
npx --yes git+https://github.com/zero-click/web-search-plus-cli.git
```

安装器会在需要时下载 `uv`，并将 Python CLI 安装到独立工具环境。若安装输出提示工具目录未加入 `PATH`，可通过 `~/.local/bin/web-search-plus` 调用默认位置的命令。搜索需要在生成的 `~/.config/web-search-plus-cli/providers.env` 中填入至少一个服务的凭证。

```sh
web-search-plus --env-file "$HOME/.config/web-search-plus-cli/providers.env" doctor
```

### 从源码安装

需要 Python 3.11 或更新版本。以下命令从项目目录安装到独立虚拟环境。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
source .venv/bin/activate
web-search-plus --help
web-search-plus providers
web-search-plus doctor
```

也可直接调用项目内的 `.venv/bin/web-search-plus`。Agent 使用说明见 [SKILL.md](skills/web-search-plus/SKILL.md)。

## 服务与配置

| Provider | 搜索 | 提取 | 配置 |
| --- | --- | --- | --- |
| `brave` | 支持 | — | `BRAVE_API_KEY` |
| `serper` | 支持 | 支持 | `SERPER_API_KEY` |
| `exa` | 支持 | — | `EXA_API_KEY` |
| `tavily` | 支持 | 支持 | `TAVILY_API_KEY` |
| `searxng` | 支持 | — | `SEARXNG_INSTANCE_URL`，或 TOML 中的 `searxng_url` |
| `firecrawl` | 支持 | 支持 | `FIRECRAWL_API_KEY` |
| `direct` | — | 支持 | 公共 HTTP(S) 静态页面，无需凭证 |

搜索至少需要一项配置。SearXNG 使用自行配置的实例，需在实例的 `search.formats` 中启用 JSON。Brave、Serper、Exa、Tavily 和 Firecrawl 的 API 请求可能计入账户额度。[SearXNG Search API](https://docs.searxng.org/dev/search_api.html)

从项目目录复制模板。以下命令保留已有配置文件。

```sh
config_dir="$HOME/.config/web-search-plus-cli"
(umask 077
 mkdir -p "$config_dir"
 cp -n config.example.toml "$config_dir/config.toml"
 cp -n .env.example "$config_dir/providers.env")
```

- [`config.example.toml`](config.example.toml) 是非敏感设置模板，包括路由顺序、查询数量、请求超时、重试和缓存。CLI 默认读取 `~/.config/web-search-plus-cli/config.toml`。也可以用 `--config` 或 `WEB_SEARCH_PLUS_CONFIG` 指定文件，显式参数优先。
- [`.env.example`](.env.example) 是凭证模板。只填写要用的服务，例如 `TAVILY_API_KEY` 或 `FIRECRAWL_API_KEY`。实际凭证保存在项目外的 `providers.env`。通过 `--env-file` 指定该文件，或为代理进程设置 `WEB_SEARCH_PLUS_ENV_FILE`。CLI 按字面值读取文件，支持引号和 `export` 前缀。

填写后，在项目目录运行离线检查。若代理可直接收到 Key，也可以只注入相应进程环境变量。

```sh
.venv/bin/web-search-plus --env-file "$config_dir/providers.env" doctor
```

同名进程变量优先于 dotenv 文件，空环境变量可屏蔽文件中的值。数值配置的优先级从高到低为命令行参数、`WEB_SEARCH_PLUS_COUNT` 等同名大写环境变量、TOML、内置默认值。路由列表可重新排序或删减，手动指定的 provider 仍可使用。配置文件、环境和缓存均独立于 Hermes。

缓存使用 SQLite。绝对路径 `$XDG_CACHE_HOME` 优先，否则 macOS 使用 `~/Library/Caches`，其他系统使用 `~/.cache`，子目录均为 `web-search-plus-cli/`。缓存最多保留 256 项，按 TTL 判定有效性，并按 provider 和账户或实例区分。缓存会保存来源正文和结果 URL。使用 `--no-cache` 可跳过本次读写。设置 `cache_ttl = 0` 可关闭缓存。

## 命令示例

```sh
web-search-plus search "Python asyncio TaskGroup" --provider auto --count 5
web-search-plus search "Python release notes" --provider brave --fallback \
  --time-range month --include-domain python.org --exclude-domain discuss.python.org
web-search-plus search "SQLite WAL" --research --count 8 --budget 25
web-search-plus extract "https://example.com" --provider direct --format markdown
web-search-plus --env-file ~/.config/web-search-plus-cli/providers.env doctor
web-search-plus --config /path/to/config.toml providers
```

- `auto` 按配置顺序尝试可用服务，在得到非空结果后返回。空搜索可继续回退。如果后续服务全部失败，CLI 仍返回已成功收到的空结果。
- 显式指定 provider 时，使用 `--fallback` 才启用后续候选。提取遇到明确的页面不存在或地址安全校验失败会结束回退。
- `--count` 为 1 至 20。域名过滤使用裸域名，可重复提供 `--include-domain` 或 `--exclude-domain`。结果按域名及其子域过滤。过滤和去重后可能少于请求数量。
- `--time-range` 支持 `hour`、`day`、`week`、`month`、`year`。当前 Serper、Exa 和 Firecrawl 支持 `hour`。其他时间语义由服务和其底层索引决定。用 `providers` 查看各服务支持的范围。
- `--budget` 为整次网络操作设限，单位为秒，范围 0.1 至 120。DNS、重定向、重试和回退共享该预算。`--request-timeout` 为单次请求设限，范围 0.1 至 60 秒。`--retries` 范围为 0 至 2，每个 provider 仅重试暂时的网络错误或部分 5xx 状态。已经发出的请求可能计入额度。
- `--research` 在同一总预算内按路由顺序检索已配置服务，交错合并并去重，保留成功返回的部分结果。它使用 `auto`，并可能产生多家服务的调用费用。

## 输出协议

`search` 和 `extract` 成功时，stdout 默认输出单个 JSON 对象。用于人工阅读时可指定 `--format markdown`。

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

提取使用 `requested_url` 字段，并在 `results` 中返回一条正文。每条结果包含实际 provider 和来源 URL。标题、摘要 `snippet`、正文 `content`、描述 `description`、作者 `author`、索引来源 `engine` 和日期在相应服务返回且可用时出现。`published_at` 或 `date` 保留服务提供的日期语义和格式，可能代表发布时间、更新时间或相对时间。`retrieved_at` 是 UTC 获取时间，缓存命中时沿用原值。

Research 增加 `mode: "research"` 和 `providers`。多个服务成功时，顶层 `provider` 为 `null`，每条结果仍保留实际 provider、`retrieved_at` 和 `cached`。顶层时间取成功服务中的最新获取时间，且只在所有成功服务均命中缓存时将顶层 `cached` 设为 `true`。

`providers` 和 `doctor` 返回 JSON 配置状态。`doctor` 离线检查可用设置，无法判断凭证的认证状态或剩余额度。检查正常完成时退出码为 0，`search_ready: false` 表示自动搜索没有可用设置。

失败时 stdout 为空，stderr 输出 `error.code`、`error.message` 及适用的 `required_env`、`attempts`、`http_status`，其中 `attempts` 记录各服务的结果状态。参数语法错误也可能输出一行用法。

| 退出码 | 含义 |
| --- | --- |
| 0 | 成功，包括搜索成功且 `results: []` |
| 2 | 参数无效（`invalid_input`） |
| 3 | 缺少配置（`configuration_missing`）或配置无法读取（`configuration_invalid`） |
| 4 | 认证或访问失败（`authentication_failed`） |
| 5 | 额度不足（`quota_exhausted`）或请求限流（`rate_limited`） |
| 6 | 网络失败（`network_failure`）或总预算耗尽（`budget_exhausted`） |
| 7 | 服务端错误、请求被 API 拒绝或响应不符合预期（`upstream_failure`） |
| 8 | 网页不可读（`source_unavailable`）、不存在（`source_not_found`）或地址受限（`source_unsafe`） |

## 使用限制

- `direct` 提取公开静态 HTML 或纯文本，验证每次重定向的目标地址。它不运行 JavaScript，也不携带登录会话。单次成功响应上限为 2 MiB，网络请求使用系统 DNS 和直接连接。
- 搜索查询会发往参与搜索的服务。托管提取会将源 URL（含查询参数）发送给 Serper、Tavily 或 Firecrawl，并由服务处理其抓取和跳转。只使用本机网络提取时指定 `--provider direct`，省略 `--fallback`。
- Brave 对包含域名操作符的查询限制为 600 字符、75 个词。Firecrawl 的查询上限为 500 字符。Serper 遇到无法本地还原的 Google 来源跳转时会跳过该结果。
- Python 调用可使用 `web_search_plus.engine.Engine` 和 `web_search_plus.providers.Search`，返回与 CLI 对应的数据对象。调用者为 Engine 提供可信的 `httpx.AsyncClient(trust_env=False)`。提取时保持 HTTP/1.1，避免代理和自定义认证。

## 开发与来源

```sh
.venv/bin/python -m pip install '.[test]'
.venv/bin/python -m pytest --cov=web_search_plus --cov-fail-under=80
```

上游代码来源和变更记录见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。[MIT 许可证](LICENSE)
