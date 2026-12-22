"""Builds the Telegram card from the scheme's template: HTML parts and the two buttons.

The template is plain text with marks like {{текст}} and **bold** words. A line whose marks
all came out empty (no username, no link to the message…) disappears. Long cards are split
into several messages; no text is cut off.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime
from html import escape

from .i18n import N_, tr
from .marks import canonical, translated
from .models import Group, Message

LIMIT = 4096  # Telegram counts visible text in UTF-16 units
MISSED_NOTE = N_("⏱ пришло, пока комп был выключен")
RECHECK_NOTE = N_("🔁 найдено при перепроверке")
# lines at the top of a card that changed after it was sent
EDITED_HEAD = N_("✏️ Автор изменил сообщение, карточка обновлена")
GLUED_HEAD = N_("➕ Автор дописал сообщение, карточка обновлена")
FOUND_AFTER_EDIT = N_("✏️ Стало заказом после правки автора")
NOT_ORDER_HEAD = N_("⚪️ После правки это уже не похоже на заказ")
DELETED_HEAD = N_("🔴 Сообщение удалено, нажимать нет смысла")
MOVED_HEAD = N_("🔁 Карточка обновлена, новая ниже")


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def message_link(message: Message) -> str | None:
    """None for ordinary (basic) groups: they have no links to messages."""
    if message.chat_username:
        return f"https://t.me/{message.chat_username}/{message.msg_id}"
    if message.chat_type.endswith(("supergroup", "channel")):
        return f"https://t.me/c/{message.chat_id}/{message.msg_id}"  # bare id, no -100
    return None


def author_link(message: Message) -> str | None:
    return f"https://t.me/{message.author_username}" if message.author_username else None


def _cut(text: str, limit: int) -> int:
    """How many characters of `text` fit into `limit` UTF-16 units."""
    used = 0
    for index, char in enumerate(text):
        used += 2 if ord(char) > 0xFFFF else 1
        if used > limit:
            return index
    return len(text)


def split_text(text: str, first: int, rest: int) -> list[str]:
    """Splits without losing text, preferably at a line break or a space."""
    parts, limit = [], first
    while utf16_len(text) > limit:
        end = _cut(text, limit)
        space = max(text.rfind("\n", 0, end + 1), text.rfind(" ", 0, end + 1))
        if space > end // 2:
            parts.append(text[:space])
            text = text[space + 1:]
        else:
            parts.append(text[:end])
            text = text[end:]
        limit = rest
    return parts + [text]


CARD_MARKS = ["заголовок", "время", "автор", "ник автора", "чат", "текст", "написать человеку",
              "перейти к сообщению", "ссылка на сообщение", "ссылка на автора", "есть фото",
              "пометка о пропущенном"]
LINKS = {"написать человеку": N_("Написать человеку"),
         "перейти к сообщению": N_("Перейти к сообщению")}
DEFAULT_TEMPLATE = """**{{заголовок}}**
{{время}}
{{автор}} · {{чат}}

{{текст}}

{{написать человеку}}
{{перейти к сообщению}}
{{пометка о пропущенном}}"""
_TOKEN = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}|\*\*")


def default_template() -> str:
    """The template a new scheme starts with, its marks in the chosen language."""
    return translated(DEFAULT_TEMPLATE)


@dataclass
class CardSettings:
    template: str = field(default_factory=default_template)
    photos: bool = True
    gifs: bool = True
    files: bool = False  # heavy to download
    buttons: bool = True  # «Не заказ» and «Реклама»


def card_values(group: Group, title: str, missed: bool | str = False,
                extra: dict[str, str] | None = None) -> dict[str, str]:
    """missed: True for MISSED_NOTE, or the note itself (for example RECHECK_NOTE)."""
    """Plain values for the marks; the two link marks hold their addresses."""
    m = group.first
    return {
        "заголовок": " ".join(title.split())[:100] or tr("Новый заказ"),
        "время": datetime.fromtimestamp(m.date).strftime("%d.%m.%Y %H:%M"),
        "автор": m.author_name[:100],
        "ник автора": f"@{m.author_username}" if m.author_username else "",
        "чат": m.chat_title[:100],
        "текст": group.shown,
        "написать человеку": author_link(m) or "",
        "перейти к сообщению": message_link(m) or "",
        "ссылка на сообщение": message_link(m) or "",
        "ссылка на автора": author_link(m) or "",
        "есть фото": tr("да") if any(x.has_media for x in group.messages) else tr("нет"),
        "пометка о пропущенном": tr(missed) if isinstance(missed, str) else
        tr(MISSED_NOTE) if missed else "",
        **(extra or {}),
    }


def segments(template: str, values: dict[str, str]) -> list[tuple[str, str, str]]:
    """(kind, visible text, address): kind is "plain", "bold" or "link"."""
    result: list[tuple[str, str, str]] = []
    lines: list[list[tuple[str, str, str]]] = []
    for line in template.split("\n"):
        pieces, bold, marks, filled, position = [], False, 0, 0, 0
        for found in _TOKEN.finditer(line):
            if found.start() > position:
                pieces.append(("bold" if bold else "plain", line[position:found.start()], ""))
            position = found.end()
            if found.group(0) == "**":
                bold = not bold
                continue
            key = canonical(found.group(1))
            value = str(values.get(key, "")).strip()
            marks += 1
            if not value:
                continue
            filled += 1
            if key in LINKS:
                pieces.append(("link", tr(LINKS[key]), value))
            else:
                pieces.append(("bold" if bold else "plain", value, ""))
        if position < len(line):
            pieces.append(("bold" if bold else "plain", line[position:], ""))
        if marks and not filled:
            continue  # nothing to show here: no username, no link…
        lines.append(pieces)
    blank = True
    for pieces in lines:
        empty = not any(text.strip() for _, text, _ in pieces)
        if empty and blank:
            continue  # at most one empty line in a row, none at the top
        if result:
            result.append(("plain", "\n", ""))
        result.extend(pieces if not empty else [])
        blank = empty
    while result and not result[-1][1].strip():
        result.pop()
    return result


def _html(kind: str, text: str, url: str) -> str:
    if kind == "link":
        return f'<a href="{escape(url)}">{escape(text)}</a>'
    return f"<b>{escape(text)}</b>" if kind == "bold" and text.strip() else escape(text)


def build_card(group: Group, title: str, missed: bool | str = False,
               template: str | None = None,
               extra: dict[str, str] | None = None, head: str = "") -> list[str]:
    """HTML messages of at most LIMIT visible characters each. head: a bold line on top."""
    pieces = segments(template or DEFAULT_TEMPLATE, card_values(group, title, missed, extra))
    if not any(text.strip() for _, text, _ in pieces):
        pieces = [("plain", group.shown or title, "")]  # the template showed nothing
    if head:
        pieces = [("bold", tr(head), ""), ("plain", "\n\n", "")] + pieces
    parts: list[list[tuple[str, str, str]]] = [[]]
    used = 0
    for kind, text, url in pieces:
        size = utf16_len(text)
        if used + size <= LIMIT:
            parts[-1].append((kind, text, url))
            used += size
            continue
        if kind == "link" or LIMIT - used < 100:
            parts.append([])
            used = 0
            if kind == "link" or size <= LIMIT:
                parts[-1].append((kind, text, url))
                used = size
                continue
        chunks = split_text(text, LIMIT - used, LIMIT)
        parts[-1].append((kind, chunks[0], url))
        for chunk in chunks[1:]:
            parts.append([(kind, chunk, url)])
        used = utf16_len(chunks[-1])
    return [html for part in parts if (html := "".join(_html(*p) for p in part).strip())]


def with_head(parts: list[str], head: str) -> list[str]:
    """Puts a bold line on top of a card that is already built."""
    if not parts:
        return parts
    return [f"<b>{escape(tr(head))}</b>\n\n{parts[0]}", *parts[1:]]


def keyboard(card_id: int) -> dict:
    return {"inline_keyboard": [[
        {"text": tr("Не заказ"), "callback_data": f"no:{card_id}"},
        {"text": tr("Реклама"), "callback_data": f"ad:{card_id}"},
    ]]}
