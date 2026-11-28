# Repository guide for agents

## Layout

- `src/web_search_plus/` contains the Python CLI, provider adapters, and reusable engine.
- `npm/` contains the `npx` installer. Keep Node.js specific to installation so the installed CLI can run independently.
- `skills/web-search-plus/SKILL.md` is the user-installable Skill. Keep its examples aligned with the CLI.
- Use the English `README.md` and `README.zh-CN.md` for the quick start. Put configuration and protocol details in `docs/cli-reference.md`.

## Compatibility and attribution

- Preserve the documented JSON fields, provider names, and exit codes when changing the CLI. Keep the total time budget shared across retries and fallback attempts.
- Keep actual credentials out of source, fixtures, and diagnostics. Use synthetic credentials and mocked or local HTTP traffic in tests.
- Retain the MIT notices and update `THIRD_PARTY_NOTICES.md` when adapting additional upstream code.

## Verification

Install the checkout into a virtual environment before testing so tests exercise the current source and the installed console entry point.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[test]'
.venv/bin/python -m pytest --cov=web_search_plus --cov-fail-under=80
```

For installer changes, also inspect the file list from `npm pack --dry-run` and run the packed installer in a temporary home.
