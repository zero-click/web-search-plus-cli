# Web Search Plus CLI

Shamelessly copied from [hermes-web-search-plus](https://github.com/robbyczgw-cla/hermes-web-search-plus).

[简体中文](README.zh-CN.md)

Search the web across multiple providers and extract text from public pages. The Python CLI returns JSON for Pi, Codex, and other agents that can run local commands.

## Install

Requires macOS or Linux, Node.js 22.20+, and Python 3.11+ with `venv` and `ensurepip`. Installing from a private repository requires Git read access.

```sh
npx --yes git+https://github.com/zero-click/web-search-plus-cli.git
```

This installs the CLI, the Pi and Codex Skill, and blank configuration templates. For search, add a provider key to `~/.config/web-search-plus-cli/providers.env`. Direct extraction works without a key.

## Try it

```sh
export WEB_SEARCH_PLUS_ENV_FILE="$HOME/.config/web-search-plus-cli/providers.env"
web-search-plus doctor
web-search-plus search "Python asyncio TaskGroup" --count 5
web-search-plus extract "https://example.com" --provider direct
```

Search supports Brave, Serper, Exa, Tavily, SearXNG, and Firecrawl. Extraction supports direct fetching, Serper, Tavily, and Firecrawl.

[CLI reference](docs/cli-reference.md) · [Agent Skill](skills/web-search-plus/SKILL.md)

## License

MIT. Provider adapters draw on [hermes-web-search-plus](https://github.com/robbyczgw-cla/hermes-web-search-plus). See [third-party notices](THIRD_PARTY_NOTICES.md) and the [license](LICENSE).
