# Web Search Plus CLI

[English](README.md)

通过多个服务搜索网页、提取公开网页的正文。Python CLI 输出 JSON，供 Pi、Codex 等能运行本地命令的 Agent 使用。

## 安装

需要 macOS 或 Linux、Node.js 22.20+，以及带 `venv` 和 `ensurepip` 的 Python 3.11+。仓库为私有时，本机 Git 需有读取权限。

```sh
npx --yes git+https://github.com/zero-click/web-search-plus-cli.git
```

这条命令会安装 CLI、Pi 和 Codex 的 Skill，以及空白配置模板。使用搜索前，在 `~/.config/web-search-plus-cli/providers.env` 中填入一个服务的 API Key。本机直读网页无需凭证。

## 快速上手

```sh
export WEB_SEARCH_PLUS_ENV_FILE="$HOME/.config/web-search-plus-cli/providers.env"
web-search-plus doctor
web-search-plus search "Python asyncio TaskGroup" --count 5
web-search-plus extract "https://example.com" --provider direct
```

搜索支持 Brave、Serper、Exa、Tavily、SearXNG 和 Firecrawl。网页提取支持本机直读、Serper、Tavily 和 Firecrawl。

[CLI 参考文档（英文）](docs/cli-reference.md) · [Agent Skill](skills/web-search-plus/SKILL.md)

## 许可证

MIT。服务适配器参考了 [hermes-web-search-plus](https://github.com/robbyczgw-cla/hermes-web-search-plus)。详见[第三方署名](THIRD_PARTY_NOTICES.md)和[许可证](LICENSE)。
