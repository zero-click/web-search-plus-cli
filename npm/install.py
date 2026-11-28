"""Install the bundled Python CLI and Skill from a single npm entry point."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

_UV_VERSION = (0, 13, 4)


def run(argv: list[str], **kwargs) -> None:
    subprocess.run(argv, check=True, **kwargs)


def uv_executable(temporary: Path) -> str:
    existing = shutil.which("uv")
    if existing:
        try:
            result = subprocess.run([existing, "--version"], capture_output=True, text=True,
                                    check=True, timeout=5)
            match = re.match(r"uv (\d+)\.(\d+)\.(\d+)(?:\s|$)", result.stdout)
            if match and tuple(map(int, match.groups())) >= _UV_VERSION:
                return existing
        except (OSError, subprocess.SubprocessError):
            pass
    bootstrap = temporary / "bootstrap"
    try:
        venv.create(bootstrap, with_pip=True)
    except subprocess.CalledProcessError:
        raise OSError("Unable to bootstrap pip. Use Python 3.11+ with venv and ensurepip.") from None
    run([
        str(bootstrap / "bin/python"), "-m", "pip", "install",
        "--disable-pip-version-check", "--no-input", "uv==" + ".".join(map(str, _UV_VERSION)),
    ])
    return str(bootstrap / "bin/uv")


def configure(root: Path, home: Path) -> None:
    directory = home / ".config/web-search-plus-cli"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    if directory.is_symlink():
        raise OSError("The configuration directory is a symlink.")
    for template, name in (
        ("config.example.toml", "config.toml"), (".env.example", "providers.env"),
    ):
        content = (root / template).read_bytes()
        try:
            with open(directory / name, "xb",
                      opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
                stream.write(content)
        except FileExistsError:
            continue


def install(root: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="web-search-plus-install-") as temporary:
        run([
            uv_executable(Path(temporary)), "tool", "install", "--python", sys.executable,
            "--reinstall-package", "web-search-plus-cli", str(root),
        ])
    # npm exec exports its invocation options to children. Do not reuse the outer package/command.
    skill_env = {key: value for key, value in os.environ.items()
                 if key.lower() not in {"npm_config_package", "npm_config_call"}}
    run([
        "npx", "--yes", "--package", "skills@1.9.1", "--",
        "skills", "add", str(root / "skills/web-search-plus"),
        "--global", "--agent", "pi", "codex", "--skill", "web-search-plus", "--yes",
    ], env={**skill_env, "DISABLE_TELEMETRY": "1"})
    configure(root, Path.home())
    print("Installed web-search-plus and the Pi/Codex Skill.")
    print("For search, fill in a provider key in ~/.config/web-search-plus-cli/providers.env.")


if __name__ == "__main__":
    try:
        install(Path(__file__).resolve().parents[1])
    except subprocess.CalledProcessError as error:
        print(f"Installation step failed (exit {error.returncode}). See the output above.",
              file=sys.stderr)
        raise SystemExit(1) from None
    except (OSError, ValueError) as error:
        print(f"Installation failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
