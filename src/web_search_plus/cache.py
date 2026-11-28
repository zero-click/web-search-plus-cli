"""Small bounded cache with atomic SQLite updates."""

import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path


class Cache:
    def __init__(self, directory: Path):
        self.directory = directory

    @contextmanager
    def _connection(self):
        self.directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        path = self.directory / "results-v1.sqlite3"
        fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(path, timeout=0)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, ts REAL, value TEXT)"
            )
            yield connection

    def get(self, key: str, ttl: int) -> dict | None:
        try:
            with self._connection() as connection:
                entry = connection.execute(
                    "SELECT value FROM cache WHERE key = ? AND ts > ?", (key, time.time() - ttl),
                ).fetchone()
                return json.loads(entry[0]) if entry else None
        except (OSError, sqlite3.Error, ValueError, RecursionError):
            return None

    def put(self, key: str, value: dict) -> None:
        try:
            with self._connection() as connection:
                connection.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
                                   (key, time.time(), json.dumps(value, ensure_ascii=False)))
                connection.execute(
                    "DELETE FROM cache WHERE key IN "
                    "(SELECT key FROM cache ORDER BY ts DESC LIMIT -1 OFFSET 256)"
                )
        except (OSError, sqlite3.Error, ValueError):
            pass  # A busy or unavailable cache must not discard a successful result.


def cache_key(parts: dict, credential: str | None) -> str:
    raw = json.dumps([parts, credential], sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(raw.encode()).hexdigest()
