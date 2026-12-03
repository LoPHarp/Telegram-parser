"""SQLite state: duplicate hashes, blacklist, funnel journal, cards and their marks."""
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
CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER, msg_ids TEXT, author_id TEXT, author_name TEXT, text TEXT,
    parts TEXT, sent_at INTEGER
);
CREATE TABLE IF NOT EXISTS marks (card_id INTEGER PRIMARY KEY, kind TEXT, ts INTEGER);
"""


class State:
    def __init__(self, path: Path | str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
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

    def recent(self, limit: int) -> list:
        query = "SELECT * FROM journal ORDER BY id DESC LIMIT ?"
        return self.db.execute(query, (limit,)).fetchall()

    def add_card(self, group: Group, parts: str) -> int:
        m = group.first
        return self.db.execute(
            "INSERT INTO cards (chat_id, msg_ids, author_id, author_name, text, parts)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (m.chat_id, json.dumps(group.msg_ids), m.author_id, m.author_name, group.text, parts),
        ).lastrowid

    def card(self, card_id: int):
        return self.db.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()

    def unsent_cards(self) -> list[int]:
        query = "SELECT id FROM cards WHERE sent_at IS NULL ORDER BY id"
        return [row["id"] for row in self.db.execute(query)]

    def mark_card_sent(self, card_id: int, now: int) -> None:
        self.db.execute("UPDATE cards SET sent_at = ? WHERE id = ?", (now, card_id))

    def mark(self, card_id: int, kind: str) -> None:
        """kind: "no" (not an order) or "ad". The latest press wins."""
        self.db.execute("INSERT OR REPLACE INTO marks VALUES (?, ?, strftime('%s', 'now'))",
                        (card_id, kind))

    def examples(self, limit: int = 20) -> list[tuple[str, str]]:
        """The brigade's latest marks as (text, label) for the Sonnet prompt."""
        rows = self.db.execute(
            "SELECT c.text, m.kind FROM marks m JOIN cards c ON c.id = m.card_id"
            " ORDER BY m.ts DESC, m.card_id DESC LIMIT ?", (limit,))
        labels = {"no": "не заказ", "ad": "реклама"}
        return [(row["text"], labels[row["kind"]]) for row in rows]

    def commit(self) -> None:
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()
