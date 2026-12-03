"""SQLite state: hashes, blacklist, journal, cards, marks, reading progress, retries."""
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
CREATE TABLE IF NOT EXISTS progress (chat_id INTEGER PRIMARY KEY, last_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS seen (chat_id INTEGER, msg_id INTEGER, PRIMARY KEY (chat_id, msg_id));
CREATE TABLE IF NOT EXISTS retries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payload TEXT, next_try INTEGER, attempts INTEGER NOT NULL DEFAULT 1
);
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

    def last_id(self, chat_id: int) -> int | None:
        row = self.db.execute("SELECT last_id FROM progress WHERE chat_id = ?",
                              (chat_id,)).fetchone()
        return row["last_id"] if row else None

    def set_last_id(self, chat_id: int, msg_id: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO progress VALUES (?, ?)", (chat_id, msg_id))

    def is_seen(self, chat_id: int, msg_id: int) -> bool:
        query = "SELECT 1 FROM seen WHERE chat_id = ? AND msg_id = ?"
        return self.db.execute(query, (chat_id, msg_id)).fetchone() is not None

    def mark_seen(self, chat_id: int, msg_id: int) -> None:
        self.db.execute("INSERT OR IGNORE INTO seen VALUES (?, ?)", (chat_id, msg_id))

    def purge_seen(self, keep: int = 1000) -> None:
        """Ids well below the last processed one are never asked for again."""
        self.db.execute("DELETE FROM seen WHERE msg_id < (SELECT last_id - ? FROM progress"
                        " WHERE progress.chat_id = seen.chat_id)", (keep,))

    def add_retry(self, payload: str, next_try: int) -> None:
        self.db.execute("INSERT INTO retries (payload, next_try) VALUES (?, ?)",
                        (payload, next_try))

    def due_retry(self, now: int):
        query = "SELECT * FROM retries WHERE next_try <= ? ORDER BY id LIMIT 1"
        return self.db.execute(query, (now,)).fetchone()

    def postpone_retry(self, retry_id: int, next_try: int) -> None:
        self.db.execute("UPDATE retries SET next_try = ?, attempts = attempts + 1 WHERE id = ?",
                        (next_try, retry_id))

    def drop_retry(self, retry_id: int) -> None:
        self.db.execute("DELETE FROM retries WHERE id = ?", (retry_id,))

    def commit(self) -> None:
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()
