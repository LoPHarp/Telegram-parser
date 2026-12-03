"""Streaming reader of Telegram Desktop JSON exports."""
import heapq
from collections.abc import Iterator
from pathlib import Path

import ijson

from .models import Message


def _flatten(value) -> str:
    """`text` is a string or a list of strings and entity dicts."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_flatten(v) for v in value)
    if isinstance(value, dict):
        return _flatten(value.get("text", ""))
    return ""


def _rich_text(node) -> str:
    """Text of a `rich_message`: nested blocks, each with its own text."""
    if isinstance(node, list):
        return "\n".join(filter(None, (_rich_text(n) for n in node)))
    if isinstance(node, dict):
        parts = [_flatten(node.get("text", ""))]
        parts += [_rich_text(node[k]) for k in ("blocks", "items") if k in node]
        return "\n".join(filter(None, parts))
    return ""


def read_header(path: Path) -> dict:
    header = {}
    with open(path, "rb") as f:
        for prefix, event, value in ijson.parse(f):
            if prefix in ("name", "type", "id"):
                header[prefix] = value
            if prefix == "messages":
                break
    return header


def parse_message(raw: dict, header: dict) -> Message:
    service = raw.get("type") != "message"
    author_id = raw.get("from_id") or raw.get("actor_id")
    text = _flatten(raw.get("text", ""))
    if not text and "rich_message" in raw:
        text = _rich_text(raw["rich_message"])
    return Message(
        chat_id=int(header.get("id", 0)),
        chat_title=header.get("name") or "",
        chat_type=header.get("type") or "",
        msg_id=int(raw["id"]),
        date=int(raw.get("date_unixtime", 0)),
        author_id=author_id,
        author_name=raw.get("from") or raw.get("actor") or "",
        text=text,
        has_media=any(k in raw for k in ("photo", "file", "media_type")),
        is_service=service,
    )


def iter_export(path: Path) -> Iterator[Message]:
    header = read_header(path)
    with open(path, "rb") as f:
        for raw in ijson.items(f, "messages.item"):
            yield parse_message(raw, header)


def find_exports(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted(root.rglob("*.json"))


def iter_all(paths: list[Path]) -> Iterator[Message]:
    """All chats merged by time, so cross-chat duplicates work as they do live."""
    return heapq.merge(*(iter_export(p) for p in paths), key=lambda m: m.date)
