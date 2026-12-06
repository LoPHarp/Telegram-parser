"""SQLite state: hashes, blacklist, journal, cards, marks, progress, retries, spending."""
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
CREATE TABLE IF NOT EXISTS usage (
    day TEXT, stage TEXT, calls INTEGER, cost REAL, PRIMARY KEY (day, stage)
);
CREATE INDEX IF NOT EXISTS journal_date ON journal (date);
"""
# columns added after the first databases were created
_NEW_COLUMNS = [
    ("hashes", "owner", "TEXT NOT NULL DEFAULT ''"),
    ("blacklist", "author_name", "TEXT NOT NULL DEFAULT ''"),
    ("journal", "payload", "TEXT"),
    ("journal", "corrected", "INTEGER NOT NULL DEFAULT 0"),
    ("journal", "verdict", "TEXT"),
    ("retries", "journal_id", "INTEGER"),
    ("journal", "bot_id", "TEXT NOT NULL DEFAULT ''"),
    ("cards", "bot_id", "TEXT NOT NULL DEFAULT ''"),
    ("retries", "bot_id", "TEXT NOT NULL DEFAULT ''"),
]


class State:
    def __init__(self, path: Path | str = ":memory:", keep_payload: bool = False):
        """keep_payload: the journal remembers whole messages, so a card can be made later."""
        self.keep_payload = keep_payload
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)
        for table, column, kind in _NEW_COLUMNS:
            known = [row["name"] for row in self.db.execute(f"PRAGMA table_info({table})")]
            if column not in known:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        self.db.execute("CREATE INDEX IF NOT EXISTS journal_bot ON journal (bot_id, id)")

    def adopt(self, bot_id: str) -> None:
        """Gives the rows of the one-bot version to its bot."""
        for table in ("journal", "cards", "retries"):
            self.db.execute(f"UPDATE {table} SET bot_id = ? WHERE bot_id = ''", (bot_id,))

    def forget_bot(self, bot_id: str) -> None:
        """A deleted bot: its waiting messages are not retried. The journal stays for the files."""
        self.db.execute("DELETE FROM retries WHERE bot_id = ?", (bot_id,))

    def is_duplicate(self, digest: str, now: int, ttl: int, owner: str = "") -> bool:
        """Remembers the hash. The ttl counts from the first sighting.

        A message processed again after a sudden stop is not a duplicate of itself.
        """
        row = self.db.execute("SELECT first_ts, owner FROM hashes WHERE hash = ?",
                              (digest,)).fetchone()
        if row and now - row["first_ts"] < ttl:
            return not owner or row["owner"] != owner
        self.db.execute("INSERT OR REPLACE INTO hashes (hash, first_ts, owner) VALUES (?, ?, ?)",
                        (digest, now, owner))
        return False

    def purge_hashes(self, older_than: int) -> None:
        self.db.execute("DELETE FROM hashes WHERE first_ts < ?", (older_than,))

    def block(self, author_id: str, name: str = "") -> None:
        self.db.execute("INSERT OR IGNORE INTO blacklist (author_id, author_name) VALUES (?, ?)",
                        (author_id, name))

    def unblock(self, author_id: str) -> None:
        self.db.execute("DELETE FROM blacklist WHERE author_id = ?", (author_id,))

    def blocked(self) -> list:
        return self.db.execute("SELECT * FROM blacklist ORDER BY rowid DESC").fetchall()

    def is_blocked(self, author_id: str | None) -> bool:
        if author_id is None:
            return False
        query = "SELECT 1 FROM blacklist WHERE author_id = ?"
        return self.db.execute(query, (author_id,)).fetchone() is not None

    def log(self, group: Group, reason: str, detail: str = "",
            verdict: str | None = None, bot_id: str = "") -> int:
        m = group.first
        return self.db.execute(
            "INSERT INTO journal (chat_id, chat_title, msg_ids, date, author_id, author_name,"
            " reason, detail, text, payload, verdict, bot_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (m.chat_id, m.chat_title, json.dumps(group.msg_ids), m.date, m.author_id,
             m.author_name, reason, detail, group.text,
             group.pack() if self.keep_payload else None, verdict, bot_id),
        ).lastrowid

    def relog(self, journal_id: int, reason: str, detail: str = "",
              verdict: str | None = None) -> None:
        self.db.execute("UPDATE journal SET reason = ?, detail = ?, verdict = ? WHERE id = ?",
                        (reason, detail, verdict, journal_id))

    def sent_keys(self, bot_id: str) -> set[tuple[int, str]]:
        """(chat id, message ids as JSON) of everything this scheme already sent."""
        rows = self.db.execute("SELECT chat_id, msg_ids FROM journal WHERE bot_id = ?"
                               " AND (reason = 'sent' OR corrected = 1)", (bot_id,))
        return {(row["chat_id"], row["msg_ids"]) for row in rows}

    def correct(self, journal_id: int) -> None:
        self.db.execute("UPDATE journal SET corrected = 1 WHERE id = ?", (journal_id,))

    def entry(self, journal_id: int):
        return self.db.execute("SELECT * FROM journal WHERE id = ?", (journal_id,)).fetchone()

    def entries(self, kind: str = "all", before: int | None = None, limit: int = 50,
                bot_id: str | None = None) -> list:
        """Journal rows, newest first. kind: "all", "orders" or "dropped"."""
        orders = "(reason = 'sent' OR corrected = 1)"
        where = {"all": "1", "orders": orders,
                 "dropped": f"NOT {orders} AND reason != 'pending_ai'"}[kind]
        params: tuple = (before or 2**62, limit)
        if bot_id is not None:
            where += " AND bot_id = ?"
            params = (bot_id, *params)
        return self.db.execute(
            f"SELECT * FROM journal WHERE {where} AND id < ? ORDER BY id DESC LIMIT ?",
            params).fetchall()

    def counts(self, since: int = 0, bot_id: str | None = None) -> dict[str, int]:
        where, params = "date >= ?", (since,)
        if bot_id is not None:
            where, params = where + " AND bot_id = ?", (since, bot_id)
        row = self.db.execute(
            "SELECT COUNT(*) AS total,"
            " SUM(reason = 'sent' OR corrected = 1) AS sent,"
            " SUM(reason = 'pending_ai' AND corrected = 0) AS waiting"
            f" FROM journal WHERE {where}", params).fetchone()
        sent, waiting = row["sent"] or 0, row["waiting"] or 0
        return {"read": row["total"], "sent": sent, "dropped": row["total"] - sent - waiting}

    def add_usage(self, day: str, stage: str, cost: float) -> None:
        self.db.execute(
            "INSERT INTO usage VALUES (?, ?, 1, ?) ON CONFLICT (day, stage)"
            " DO UPDATE SET calls = calls + 1, cost = cost + excluded.cost", (day, stage, cost))

    def spending(self, month: str) -> dict[str, float]:
        """month: "2026-12". Dollars by stage."""
        rows = self.db.execute("SELECT stage, SUM(cost) AS cost FROM usage WHERE day LIKE ?"
                               " GROUP BY stage", (month + "-%",))
        return {row["stage"]: row["cost"] for row in rows}

    def recent(self, limit: int) -> list:
        query = "SELECT * FROM journal ORDER BY id DESC LIMIT ?"
        return self.db.execute(query, (limit,)).fetchall()

    def add_card(self, group: Group, parts: str, bot_id: str = "") -> int:
        m = group.first
        return self.db.execute(
            "INSERT INTO cards (chat_id, msg_ids, author_id, author_name, text, parts, bot_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (m.chat_id, json.dumps(group.msg_ids), m.author_id, m.author_name, group.text, parts,
             bot_id),
        ).lastrowid

    def card(self, card_id: int):
        return self.db.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()

    def unsent_cards(self, bot_id: str = "") -> list[int]:
        query = "SELECT id FROM cards WHERE sent_at IS NULL AND bot_id = ? ORDER BY id"
        return [row["id"] for row in self.db.execute(query, (bot_id,))]

    def mark_card_sent(self, card_id: int, now: int) -> None:
        self.db.execute("UPDATE cards SET sent_at = ? WHERE id = ?", (now, card_id))

    def mark(self, card_id: int, kind: str) -> None:
        """kind: "no" (not an order), "ad" or "yes" (was an order). The latest press wins."""
        self.db.execute("INSERT OR REPLACE INTO marks VALUES (?, ?, strftime('%s', 'now'))",
                        (card_id, kind))

    def examples(self, bot_id: str = "", limit: int = 20) -> list[tuple[str, str]]:
        """This bot's latest marks as (text, label) for the Sonnet prompt."""
        rows = self.db.execute(
            "SELECT c.text, m.kind FROM marks m JOIN cards c ON c.id = m.card_id"
            " WHERE c.bot_id = ? ORDER BY m.ts DESC, m.card_id DESC LIMIT ?", (bot_id, limit))
        labels = {"no": "не заказ", "ad": "реклама", "yes": "заказ"}
        return [(row["text"], labels[row["kind"]]) for row in rows]

    def last_id(self, chat_id: int) -> int | None:
        row = self.db.execute("SELECT last_id FROM progress WHERE chat_id = ?",
                              (chat_id,)).fetchone()
        return row["last_id"] if row else None

    def set_last_id(self, chat_id: int, msg_id: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO progress VALUES (?, ?)", (chat_id, msg_id))

    def forget_chat(self, chat_id: int) -> None:
        """A chat switched on again starts from its latest message, as a new one does."""
        self.db.execute("DELETE FROM progress WHERE chat_id = ?", (chat_id,))

    def is_seen(self, chat_id: int, msg_id: int) -> bool:
        query = "SELECT 1 FROM seen WHERE chat_id = ? AND msg_id = ?"
        return self.db.execute(query, (chat_id, msg_id)).fetchone() is not None

    def mark_seen(self, chat_id: int, msg_id: int) -> None:
        self.db.execute("INSERT OR IGNORE INTO seen VALUES (?, ?)", (chat_id, msg_id))

    def purge_seen(self, keep: int = 1000) -> None:
        """Ids well below the last processed one are never asked for again."""
        self.db.execute("DELETE FROM seen WHERE msg_id < (SELECT last_id - ? FROM progress"
                        " WHERE progress.chat_id = seen.chat_id)", (keep,))

    def add_retry(self, payload: str, next_try: int, journal_id: int | None = None,
                  bot_id: str = "") -> None:
        self.db.execute("INSERT INTO retries (payload, next_try, journal_id, bot_id)"
                        " VALUES (?, ?, ?, ?)", (payload, next_try, journal_id, bot_id))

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
