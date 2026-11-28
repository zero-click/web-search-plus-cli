# 🌐 Web Search Plus CLI

借鉴自 [hermes-web-search-plus](https://github.com/robbyczgw-cla/hermes-web-search-plus)。· [English](README.md)

**把你用的搜索服务接给 Pi、Codex 或终端。** 一个 CLI 能调用六种搜索服务，也能读取找到的网页。JSON 结果里带着可引用的来源 URL 和实际使用的服务。

![Web Search Plus 终端演示，本机直读返回 Example Domain 网页正文](docs/terminal-demo.png)

> 🤖 **问 Pi**「找一下 Python asyncio TaskGroup 的官方文档。」
>
> **实测结果**　Pi 使用这个 Skill，通过 Tavily 找到了 [Python 官方文档](https://docs.python.org/3/library/asyncio-task.html)。

## ⚡ 一条命令安装

```sh
npx --yes git+https://github.com/zero-click/web-search-plus-cli.git
```

这条命令会安装 Python CLI、Pi 和 Codex 的 Skill，以及空白配置模板。需要 macOS 或 Linux、Git、Node.js 22.20+ 和带 `venv`、`ensurepip` 的 Python 3.11+。安装私有仓库需要 Git 读取权限。

## 📄 先读一页，无需 Key

```sh
web-search-plus extract https://example.com --provider direct --format markdown
```

## 🔎 接上搜索

在 `~/.config/web-search-plus-cli/providers.env` 填入一个服务的 API Key，或者配置 SearXNG 实例。重启 Pi 或 Codex 后即可加载 Skill，也可以直接在终端搜索。

```sh
export WEB_SEARCH_PLUS_ENV_FILE="$HOME/.config/web-search-plus-cli/providers.env"
web-search-plus search "Python asyncio TaskGroup" --include-domain docs.python.org --count 3
```

搜索支持 Brave、Serper、Exa、Tavily、SearXNG 和 Firecrawl，可以自动换服务，也可以用 `--research` 一次检索多个服务。读网页时可本机直读，或交给 Serper、Tavily 和 Firecrawl。

📚 [CLI 参考文档（英文）](docs/cli-reference.md) · 🧩 [Agent Skill](skills/web-search-plus/SKILL.md) · [MIT 许可证](LICENSE) · [第三方署名](THIRD_PARTY_NOTICES.md)
