"""SQLite state: hashes, blacklist, journal, cards, marks, progress, retries, spending,
every call to a model, and the messages watched for edits and deletions."""
import hashlib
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
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, bot_id TEXT, journal_id INTEGER,
    block INTEGER, model TEXT, input INTEGER, output INTEGER, cache_read INTEGER,
    cache_write INTEGER, ttl TEXT, prefix_chars INTEGER, cost REAL, passed INTEGER,
    rerun TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS calls_ts ON calls (ts);
CREATE TABLE IF NOT EXISTS tracked (
    bot_id TEXT, chat_id INTEGER, msg_id INTEGER, journal_id INTEGER,
    PRIMARY KEY (bot_id, chat_id, msg_id)
);
CREATE INDEX IF NOT EXISTS tracked_msg ON tracked (msg_id);
CREATE TABLE IF NOT EXISTS checks (
    chat_id INTEGER, msg_id INTEGER, text_hash TEXT, step INTEGER, next_check INTEGER,
    PRIMARY KEY (chat_id, msg_id)
);
CREATE INDEX IF NOT EXISTS checks_due ON checks (next_check);
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, bot_id TEXT, journal_id INTEGER,
    kind TEXT, before TEXT, after TEXT, from_block INTEGER
);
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
    ("journal", "text_hash", "TEXT"),
    ("journal", "deleted", "INTEGER NOT NULL DEFAULT 0"),
    ("journal", "edits", "INTEGER NOT NULL DEFAULT 0"),
    ("cards", "journal_id", "INTEGER"),
    ("cards", "title", "TEXT NOT NULL DEFAULT ''"),
    ("cards", "tg_chat", "INTEGER"),
    ("cards", "tg_ids", "TEXT"),
    ("cards", "deleted", "INTEGER NOT NULL DEFAULT 0"),
]


def text_hash(text: str) -> str:
    """The same words with other spaces count as the same text."""
    return hashlib.sha1(" ".join(text.split()).encode("utf-8")).hexdigest()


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
            " reason, detail, text, payload, verdict, bot_id, text_hash)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (m.chat_id, m.chat_title, json.dumps(group.msg_ids), m.date, m.author_id,
             m.author_name, reason, detail, group.text,
             group.pack() if self.keep_payload else None, verdict, bot_id,
             text_hash(group.text)),
        ).lastrowid

    def rewrite(self, journal_id: int, group: Group, reason: str, detail: str = "",
                verdict: str | None = None) -> None:
        """The message was edited or got a continuation: the entry follows it."""
        self.db.execute(
            "UPDATE journal SET msg_ids = ?, text = ?, payload = ?, text_hash = ?, reason = ?,"
            " detail = ?, verdict = ?, edits = edits + 1 WHERE id = ?",
            (json.dumps(group.msg_ids), group.text, group.pack(), text_hash(group.text),
             reason, detail, verdict, journal_id))

    def mark_deleted(self, journal_id: int) -> None:
        self.db.execute("UPDATE journal SET deleted = 1 WHERE id = ?", (journal_id,))
        self.db.execute("UPDATE cards SET deleted = 1 WHERE journal_id = ?", (journal_id,))

    def last_entry_of(self, bot_id: str, chat_id: int, author_id: str, since: int):
        """The author's latest message in this chat, for gluing a continuation to it."""
        return self.db.execute(
            "SELECT * FROM journal WHERE bot_id = ? AND chat_id = ? AND author_id = ?"
            " AND date >= ? AND deleted = 0 AND payload IS NOT NULL ORDER BY id DESC LIMIT 1",
            (bot_id, chat_id, author_id, since)).fetchone()

    # --- watching messages for edits and deletions ---

    def track(self, bot_id: str, group: Group, journal_id: int) -> None:
        for m in group.messages:
            self.db.execute("INSERT OR REPLACE INTO tracked VALUES (?, ?, ?, ?)",
                            (bot_id, m.chat_id, m.msg_id, journal_id))

    def tracked(self, chat_id: int | None, msg_id: int) -> list:
        """(bot_id, journal_id) rows. chat_id None: Telegram did not say which ordinary group."""
        if chat_id is None:
            return self.db.execute("SELECT * FROM tracked WHERE msg_id = ?",
                                   (msg_id,)).fetchall()
        return self.db.execute("SELECT * FROM tracked WHERE chat_id = ? AND msg_id = ?",
                               (chat_id, msg_id)).fetchall()

    def purge_tracked(self, older_than: int) -> None:
        self.db.execute("DELETE FROM tracked WHERE journal_id IN"
                        " (SELECT id FROM journal WHERE date < ?)", (older_than,))

    def watch(self, chat_id: int, msg_id: int, digest: str, when: int) -> None:
        """The first check of a message; a message already watched keeps its schedule."""
        self.db.execute("INSERT OR IGNORE INTO checks VALUES (?, ?, ?, 0, ?)",
                        (chat_id, msg_id, digest, when))

    def set_check_text(self, chat_id: int, msg_id: int, digest: str) -> None:
        self.db.execute("UPDATE checks SET text_hash = ? WHERE chat_id = ? AND msg_id = ?",
                        (digest, chat_id, msg_id))

    def schedule_check(self, chat_id: int, msg_id: int, digest: str, step: int,
                       when: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO checks VALUES (?, ?, ?, ?, ?)",
                        (chat_id, msg_id, digest, step, when))

    def due_checks(self, now: int, limit: int = 200) -> list:
        return self.db.execute("SELECT * FROM checks WHERE next_check <= ? ORDER BY next_check"
                               " LIMIT ?", (now, limit)).fetchall()

    def drop_check(self, chat_id: int, msg_id: int) -> None:
        self.db.execute("DELETE FROM checks WHERE chat_id = ? AND msg_id = ?", (chat_id, msg_id))

    def add_change(self, ts: int, bot_id: str, journal_id: int, kind: str, before: str,
                   after: str, from_block: int | None = None) -> None:
        """kind: "edit", "glue" (the author wrote more) or "delete"."""
        self.db.execute("INSERT INTO changes (ts, bot_id, journal_id, kind, before, after,"
                        " from_block) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (ts, bot_id, journal_id, kind, before, after, from_block))

    def changes(self, since: int = 0, bot_id: str | None = None) -> list:
        where, params = "ts >= ?", [since]
        if bot_id is not None:
            where += " AND bot_id = ?"
            params.append(bot_id)
        return self.db.execute(f"SELECT * FROM changes WHERE {where} ORDER BY id",
                               params).fetchall()

    # --- every call to a model ---

    def add_call(self, ts: int, bot_id: str, journal_id: int | None, block: int, call,
                 cost: float | None, passed: bool, rerun: str = "") -> None:
        """rerun: "" for the first check, "edit" or "glue" for a repeated one, "bad" for a call
        that gave nothing. cost: None when the model's price is not known."""
        self.db.execute(
            "INSERT INTO calls (ts, bot_id, journal_id, block, model, input, output, cache_read,"
            " cache_write, ttl, prefix_chars, cost, passed, rerun)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ts, bot_id, journal_id, block, call.model, call.input, call.output,
             call.cache_read, call.cache_write, call.ttl, call.prefix_chars, cost,
             int(passed), rerun))

    def calls(self, since: int = 0, until: int | None = None, model: str | None = None,
              bot_id: str | None = None) -> list:
        where, params = "ts >= ? AND ts < ?", [since, until or 2**62]
        if model is not None:
            where += " AND model = ?"
            params.append(model)
        if bot_id is not None:
            where += " AND bot_id = ?"
            params.append(bot_id)
        return self.db.execute(f"SELECT * FROM calls WHERE {where} ORDER BY ts, id",
                               params).fetchall()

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

    def add_card(self, group: Group, parts: str, bot_id: str = "",
                 journal_id: int | None = None, title: str = "") -> int:
        m = group.first
        return self.db.execute(
            "INSERT INTO cards (chat_id, msg_ids, author_id, author_name, text, parts, bot_id,"
            " journal_id, title) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (m.chat_id, json.dumps(group.msg_ids), m.author_id, m.author_name, group.text, parts,
             bot_id, journal_id, title),
        ).lastrowid

    def card_of(self, journal_id: int, bot_id: str):
        """The latest card made for this journal entry, if any."""
        return self.db.execute("SELECT * FROM cards WHERE journal_id = ? AND bot_id = ?"
                               " ORDER BY id DESC LIMIT 1", (journal_id, bot_id)).fetchone()

    def set_card_messages(self, card_id: int, chat: int, ids: list[int]) -> None:
        """Where the card's text went in Telegram, to edit it later."""
        self.db.execute("UPDATE cards SET tg_chat = ?, tg_ids = ? WHERE id = ?",
                        (chat, json.dumps(ids), card_id))

    def update_card(self, card_id: int, group: Group | None, parts: str, title: str) -> None:
        if group is None:
            self.db.execute("UPDATE cards SET parts = ? WHERE id = ?", (parts, card_id))
            return
        self.db.execute("UPDATE cards SET msg_ids = ?, text = ?, parts = ?, title = ?"
                        " WHERE id = ?",
                        (json.dumps(group.msg_ids), group.text, parts, title, card_id))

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

    def retry_of(self, journal_id: int):
        return self.db.execute("SELECT * FROM retries WHERE journal_id = ?",
                               (journal_id,)).fetchone()

    def update_retry(self, retry_id: int, payload: str) -> None:
        self.db.execute("UPDATE retries SET payload = ? WHERE id = ?", (payload, retry_id))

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
