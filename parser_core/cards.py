"""Builds the Telegram card: HTML parts and the two buttons."""
from datetime import datetime
from html import escape

from .models import Group, Message

LIMIT = 4096  # Telegram counts visible text in UTF-16 units
MISSED_NOTE = "⏱ пришло, пока комп был выключен"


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


def build_card(group: Group, title: str, missed: bool = False) -> list[str]:
    m = group.first
    title = " ".join(title.split())[:100] or "Новый заказ"
    date = datetime.fromtimestamp(m.date).strftime("%d.%m.%Y %H:%M")
    who = f"{m.author_name[:100] or 'Автор не указан'} · {m.chat_title[:100]}"
    head = f"<b>{escape(title)}</b>\n{date}\n{escape(who)}\n\n"
    head_length = utf16_len(f"{title}\n{date}\n{who}\n\n")

    links = [(label, url) for label, url in (("Написать человеку", author_link(m)),
                                             ("Перейти к сообщению", message_link(m))) if url]
    visible = [label for label, _ in links]
    html = [f'<a href="{escape(url)}">{label}</a>' for label, url in links]
    if missed:
        visible.append(MISSED_NOTE)
        html.append(MISSED_NOTE)
    tail = "\n\n" + "\n".join(html) if html else ""
    tail_length = utf16_len("\n\n" + "\n".join(visible)) if visible else 0

    bodies = split_text(group.text, LIMIT - head_length, LIMIT)
    used = utf16_len(bodies[-1]) + (head_length if len(bodies) == 1 else 0)
    if used + tail_length > LIMIT:
        bodies.append("")
    parts = [escape(body) for body in bodies]
    parts[0] = head + parts[0]
    parts[-1] = (parts[-1] + tail).strip()
    return parts


def keyboard(card_id: int) -> dict:
    return {"inline_keyboard": [[
        {"text": "Не заказ", "callback_data": f"no:{card_id}"},
        {"text": "Реклама", "callback_data": f"ad:{card_id}"},
    ]]}
