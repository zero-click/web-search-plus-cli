# 🌐 Web Search Plus CLI

Shamelessly copied from [hermes-web-search-plus](https://github.com/robbyczgw-cla/hermes-web-search-plus). · [简体中文](README.zh-CN.md)

**Bring your own web search providers to Pi, Codex, or any shell.** Search across six providers, read the pages you find, and get JSON with the source URL and provider for every result.

![Web Search Plus terminal demo: direct extraction returns the Example Domain page text](docs/terminal-demo.png)

> 🤖 **Ask Pi:** “Find the official Python docs for asyncio TaskGroup.”
>
> **From a test run:** Pi used this Skill to find [Python’s Coroutines and Tasks docs](https://docs.python.org/3/library/asyncio-task.html) through Tavily.

## ⚡ Install once

```sh
npx --yes git+https://github.com/zero-click/web-search-plus-cli.git
```

One command installs the Python CLI, the Pi and Codex Skill, and blank configuration templates. Requires macOS or Linux, Git, Node.js 22.20+, and Python 3.11+ with `venv` and `ensurepip`. Private repository access requires Git credentials.

## 📄 Read a page without a key

```sh
web-search-plus extract https://example.com --provider direct --format markdown
```

## 🔎 Add search

Add a provider key to `~/.config/web-search-plus-cli/providers.env` or configure a SearXNG instance. Restart Pi or Codex to pick up the Skill, or run the CLI directly.

```sh
export WEB_SEARCH_PLUS_ENV_FILE="$HOME/.config/web-search-plus-cli/providers.env"
web-search-plus search "Python asyncio TaskGroup" --include-domain docs.python.org --count 3
```

Choose Brave, Serper, Exa, Tavily, SearXNG, or Firecrawl. The CLI can fall back across providers or query several in one run with `--research`. Read pages directly or use Serper, Tavily, or Firecrawl for hosted extraction.

📚 [CLI reference](docs/cli-reference.md) · 🧩 [Agent Skill](skills/web-search-plus/SKILL.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
