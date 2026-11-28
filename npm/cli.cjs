#!/usr/bin/env node

const { spawnSync } = require("node:child_process");
const { join } = require("node:path");

const args = process.argv.slice(2);
if (args.length === 1 && ["--help", "-h"].includes(args[0])) {
  console.log("Run without arguments to install the web-search-plus CLI and its Pi/Codex Skill.");
  process.exitCode = 0;
} else if (args.length) {
  console.error("Unexpected arguments. Use --help for usage.");
  process.exitCode = 2;
} else {
  const python = ["python3", "python3.14", "python3.13", "python3.12", "python3.11", "python"]
    .find((name) => spawnSync(name, [
      "-c", "import sys; raise SystemExit(sys.version_info < (3, 11))",
    ], { stdio: "ignore" }).status === 0);

  if (python) {
    const result = spawnSync(python, [join(__dirname, "install.py")], { stdio: "inherit" });
    if (result.error) console.error("Unable to start the Web Search Plus installer.");
    process.exitCode = result.status ?? 1;
  } else {
    console.error("Web Search Plus requires Python 3.11 or newer on PATH.");
    process.exitCode = 1;
  }
}
