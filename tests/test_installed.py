import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit


def test_installed_cli_from_clean_home(tmp_path):
    seen = []

    class SearchFixture(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(parse_qs(urlsplit(self.path).query))
            body = json.dumps({"results": [{"url": "https://example.com/info",
                                "title": "Example", "content": "Excerpt", "engine": "fixture"}]})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    name = "web-search-plus.exe" if os.name == "nt" else "web-search-plus"
    executable = Path(sys.executable).with_name(name)
    with ThreadingHTTPServer(("127.0.0.1", 0), SearchFixture) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path),
                   "XDG_CACHE_HOME": str(tmp_path / "cache"),
                   "PATH": os.environ["PATH"],
                   "SEARXNG_INSTANCE_URL": f"http://127.0.0.1:{server.server_port}"}
            if os.name == "nt":
                env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

            def call(*args):
                return subprocess.run([str(executable), *args], cwd=tmp_path, env=env,
                                      capture_output=True, text=True, timeout=5)

            assert call("--help").returncode == 0
            assert call("providers").returncode == 0
            assert json.loads(call("doctor").stdout)["search_ready"]
            result = call("search", "测试查询", "--provider", "auto", "--count", "1",
                          "--time-range", "week", "--budget", "2")
            assert result.returncode == 0 and not result.stderr
            output = json.loads(result.stdout)
            assert output["provider"] == "searxng" and output["results"][0]["engine"] == "fixture"
            assert seen == [{"q": ["测试查询"], "format": ["json"], "safesearch": ["0"],
                             "time_range": ["week"]}]
            md = call("search", "测试查询", "--provider", "auto", "--count", "1",
                      "--time-range", "week", "--format", "markdown")
            assert md.returncode == 0 and "### Example" in md.stdout and len(seen) == 1
            missing = call("search", "query", "--provider", "brave")
            assert missing.returncode == 3 and not missing.stdout
            assert json.loads(missing.stderr)["error"]["required_env"] == ["BRAVE_API_KEY"]
        finally:
            server.shutdown()
            thread.join()
