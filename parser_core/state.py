"""SQLite state: duplicate hashes, blacklist, funnel journal."""
import json
import sqlite3
from pathlib import Path

from .models import Group

_SCHEMA = """
CREATE TABLE IF NOT EXISTS hashes (hash TEXT PRIMARY KEY, first_ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS blacklist (author_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY,
    chat_id INTEGER, chat_title TEXT, msg_ids TEXT, date INTEGER,
    author_id TEXT, author_name TEXT, reason TEXT, detail TEXT, text TEXT
);
CREATE INDEX IF NOT EXISTS journal_reason ON journal (reason);
"""


class State:
    def __init__(self, path: Path | str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.executescript(_SCHEMA)

    def is_duplicate(self, digest: str, now: int, ttl: int) -> bool:
        """Remembers the hash. The ttl counts from the first sighting."""
        row = self.db.execute("SELECT first_ts FROM hashes WHERE hash = ?", (digest,)).fetchone()
        if row and now - row[0] < ttl:
            return True
        self.db.execute("INSERT OR REPLACE INTO hashes VALUES (?, ?)", (digest, now))
        return False

    def purge_hashes(self, older_than: int) -> None:
        self.db.execute("DELETE FROM hashes WHERE first_ts < ?", (older_than,))

    def block(self, author_id: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO blacklist VALUES (?)", (author_id,))

    def is_blocked(self, author_id: str | None) -> bool:
        if author_id is None:
            return False
        query = "SELECT 1 FROM blacklist WHERE author_id = ?"
        return self.db.execute(query, (author_id,)).fetchone() is not None

    def log(self, group: Group, reason: str, detail: str = "") -> None:
        m = group.first
        self.db.execute(
            "INSERT INTO journal (chat_id, chat_title, msg_ids, date, author_id, author_name,"
            " reason, detail, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (m.chat_id, m.chat_title, json.dumps(group.msg_ids), m.date, m.author_id,
             m.author_name, reason, detail, group.text),
        )

    def commit(self) -> None:
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()
