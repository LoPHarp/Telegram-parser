"""Writes the journal as three JSON Lines files for later calibration.

orders.jsonl: messages that became cards; dropped.jsonl: rejected ones; all.jsonl: everything.
The files are rebuilt from the database, so later marks («Не заказ» and so on) get into them.
"""
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .cards import author_link, message_link
from .models import Group
from .i18n import N_, tr
from .pipeline import REASONS

FILES = {"orders": "orders.jsonl", "dropped": "dropped.jsonl", "all": "all.jsonl"}
MARKS = {"no": N_("не заказ"), "ad": N_("реклама"), "yes": N_("это был заказ")}
BATCH = 2000  # short reads: the running program must not wait for the export


def _batches(db_path: Path):
    last = 0
    with closing(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        while True:
            rows = db.execute(
                "SELECT j.*, (SELECT m.kind FROM cards c JOIN marks m ON m.card_id = c.id"
                " WHERE c.chat_id = j.chat_id AND c.msg_ids = j.msg_ids"
                " ORDER BY m.ts DESC LIMIT 1) AS mark"
                " FROM journal j WHERE j.id > ? ORDER BY j.id LIMIT ?", (last, BATCH)).fetchall()
            if not rows:
                return
            yield rows
            last = rows[-1]["id"]


def record(row, names: dict[str, str] | None = None) -> dict:
    result = {
        "id": row["id"],
        "scheme": (names or {}).get(row["bot_id"], ""),
        "time": _time(row["date"]),
        "chat": row["chat_title"],
        "author": row["author_name"],
        "text": row["text"],
        "result": row["reason"],
        "reason": tr(REASONS.get(row["reason"], row["reason"])),
        "detail": row["detail"] or None,
        "mark": tr(MARKS[row["mark"]]) if row["mark"] in MARKS else None,
        "ai": json.loads(row["verdict"]) if row["verdict"] else None,
        "link": None, "author_link": None, "messages": None,
    }
    if row["payload"]:
        group = Group.unpack(row["payload"])
        result["link"] = message_link(group.first)
        result["author_link"] = author_link(group.first)
        result["messages"] = [{"id": m.msg_id, "time": _time(m.date), "text": m.text,
                               "media": m.has_media} for m in group.messages]
    return result


def _time(moment: int) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).astimezone().isoformat()


def export(db_path: Path, folder: Path, names: dict[str, str] | None = None) -> None:
    """names: scheme (bot) id -> its name, written into every line."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    drafts = {kind: folder / (name + ".new") for kind, name in FILES.items()}
    files = {kind: open(path, "w", encoding="utf-8", newline="\n")
             for kind, path in drafts.items()}
    try:
        for rows in _batches(db_path):
            for row in rows:
                line = json.dumps(record(row, names), ensure_ascii=False) + "\n"
                files["all"].write(line)
                if row["reason"] == "sent" or row["corrected"]:
                    files["orders"].write(line)
                elif row["reason"] != "pending_ai":
                    files["dropped"].write(line)
    finally:
        for file in files.values():
            file.close()
    for kind, path in drafts.items():
        path.chmod(0o600)
        os.replace(path, folder / FILES[kind])  # nobody ever sees a half-written file
