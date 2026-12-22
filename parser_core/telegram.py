"""The reading account. This module only reads.

Nothing here sends, joins, or marks anything as read, and it must stay so.
"""
import asyncio
import logging
import platform
from dataclasses import dataclass

from telethon import TelegramClient, events, utils
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession
from telethon.tl import functions, types

from .config import Config
from .models import Attachment, Message

log = logging.getLogger(__name__)
CATCH_UP_CAP = 3000  # per chat, so a huge chat cannot eat the memory


@dataclass
class Chat:
    id: int  # marked id, as Telethon uses it (-100... for channels and supergroups)
    title: str
    username: str
    type: str  # e.g. "public_supergroup", "private_group"
    entity: object = None

    @property
    def forum(self) -> bool:
        """A group with topics."""
        return bool(getattr(self.entity, "forum", False))


def make_client(config: Config, session: str) -> TelegramClient:
    if not config.api_id or not config.api_hash:
        raise ValueError("Нет api_id и api_hash. Выполните: python -m parser_core set-api")
    return TelegramClient(
        StringSession(session), config.api_id, config.api_hash,
        device_model="TelegramParser", app_version="1.0", system_version=platform.system(),
        connection_retries=None, retry_delay=5,  # the app runs around the clock
        sequential_updates=True,  # keeps one author's messages in order
    )


def _username(entity) -> str:
    if name := getattr(entity, "username", None):
        return name
    for extra in getattr(entity, "usernames", None) or []:
        if extra.active:
            return extra.username
    return ""


def describe_chat(marked_id: int, entity) -> Chat | None:
    """None for private conversations: only groups and channels can be listened to."""
    if isinstance(entity, types.Channel):
        kind = "channel" if entity.broadcast else "supergroup"
    elif isinstance(entity, types.Chat) and not (entity.migrated_to or entity.left):
        kind = "group"
    else:
        return None
    username = _username(entity)
    visibility = "public" if username else "private"
    return Chat(marked_id, entity.title, username, f"{visibility}_{kind}", entity)


def to_message(raw, chat: Chat, sender) -> Message:
    bare = utils.resolve_id(chat.id)[0]
    author_id, name, username, is_bot = None, "", "", False
    if isinstance(sender, types.User):
        author_id = f"user{sender.id}"
        name = utils.get_display_name(sender)
        username, is_bot = _username(sender), bool(sender.bot)
    elif sender is not None:  # somebody writes in the name of a channel
        author_id = f"channel{sender.id}"
        name = getattr(raw, "post_author", None) or getattr(sender, "title", "")
    elif chat.type.endswith("channel"):
        author_id = f"channel{bare}"
        name = getattr(raw, "post_author", None) or chat.title
    media = getattr(raw, "media", None)
    return Message(
        topic_id=topic_of(raw) if chat.forum else None,
        chat_id=bare, chat_title=chat.title, chat_type=chat.type, chat_username=chat.username,
        msg_id=raw.id, date=int(raw.date.timestamp()),
        author_id=author_id, author_name=name, author_username=username, author_is_bot=is_bot,
        text=getattr(raw, "message", "") or "",
        has_media=media is not None and not isinstance(media, types.MessageMediaWebPage),
        grouped_id=getattr(raw, "grouped_id", None),
        is_service=isinstance(raw, types.MessageService),
        outgoing=bool(getattr(raw, "out", False)),
    )


GENERAL_TOPIC = 1  # the «General» topic of a group with topics


def topic_of(raw) -> int:
    """The topic of a message in a group with topics; the topic's id is its first message."""
    reply = getattr(raw, "reply_to", None)
    if reply is not None and getattr(reply, "forum_topic", False):
        return reply.reply_to_top_id or reply.reply_to_msg_id
    if isinstance(getattr(raw, "action", None), types.MessageActionTopicCreate):
        return raw.id
    return GENERAL_TOPIC


MAX_FILE = 20 * 1024 * 1024  # bigger files are not worth the wait: the link opens them


def _attachment_kind(raw) -> str:
    if not raw or raw.media is None:
        return ""
    if isinstance(raw.media, types.MessageMediaPhoto):
        return "photo"
    if raw.gif:
        return "gif"
    if raw.document and not (raw.video or raw.voice or raw.audio or raw.sticker or
                             raw.video_note):
        return "file"
    return ""


async def patiently(request):
    """Runs the request; when Telegram asks to wait, waits and repeats."""
    while True:
        try:
            return await request()
        except FloodWaitError as e:
            log.warning("Telegram asks to wait %s s", e.seconds)
            await asyncio.sleep(e.seconds + 1)


class TelegramSource:
    def __init__(self, client: TelegramClient):
        self.client = client
        self._chats: dict[int, Chat] = {}  # by bare id
        self._handlers: list = []

    async def chats(self) -> list[Chat]:
        """All groups and channels of the account. Also fills Telethon's entity cache."""
        dialogs = await patiently(self.client.get_dialogs)
        found = [chat for d in dialogs if (chat := describe_chat(d.id, d.entity))]
        self._chats = {utils.resolve_id(c.id)[0]: c for c in found}
        return found

    async def topics(self, chat: Chat) -> list[tuple[int, str]]:
        """(topic id, name) of a group with topics; empty for other chats."""
        if not chat.forum:
            return []
        found = await patiently(lambda: self.client(functions.messages.GetForumTopicsRequest(
            peer=chat.entity, offset_date=None, offset_id=0, offset_topic=0, limit=100)))
        return [(t.id, t.title) for t in found.topics if isinstance(t, types.ForumTopic)]

    async def _convert(self, raw, chat: Chat) -> Message:
        return to_message(raw, chat, await patiently(raw.get_sender))

    async def latest_id(self, chat: Chat) -> int:
        found = await patiently(lambda: self.client.get_messages(chat.entity, limit=1))
        return found[0].id if found else 0

    async def messages_after(self, chat: Chat, last_id: int, since: float) -> list[Message]:
        """Messages newer than both the id and the time, oldest first."""
        async def fetch():
            found = []
            async for raw in self.client.iter_messages(chat.entity, min_id=last_id,
                                                       limit=CATCH_UP_CAP):
                if raw.date.timestamp() < since:
                    break
                found.append(raw)
            return found

        return [await self._convert(raw, chat) for raw in reversed(await patiently(fetch))]

    async def attachments(self, chat_id: int, msg_ids: list[int], photos: int = 5,
                          gifs: int = 0, files: int = 0) -> list[Attachment]:
        """Photos, animations and files of these messages (chat_id is the bare id).

        Each number is the most of that kind. Videos, voice and stickers are never downloaded,
        nor anything larger than MAX_FILE.
        """
        entity = self._chats[chat_id].entity
        found = await patiently(lambda: self.client.get_messages(entity, ids=list(msg_ids)))
        left = {"photo": photos, "gif": gifs, "file": files}
        result = []
        for raw in found:
            kind = _attachment_kind(raw)
            if not kind or left[kind] <= 0 or (raw.file and (raw.file.size or 0) > MAX_FILE):
                continue
            if data := await patiently(lambda: self.client.download_media(raw, file=bytes)):
                left[kind] -= 1
                name = (raw.file.name if raw.file and raw.file.name else "") or {
                    "photo": "photo.jpg", "gif": "animation.mp4", "file": "file"}[kind]
                result.append(Attachment(kind, data, name))
        return result

    def listen(self, chats: list[Chat], callback, on_edit=None, on_delete=None) -> None:
        """Replaces the previous list of chats, if there was one.

        on_edit(message): a message was edited. on_delete(bare chat id or None, ids):
        messages were deleted; Telegram does not say the chat for ordinary groups.
        """
        by_id = {c.id: c for c in chats}

        async def handler(event):
            if chat := by_id.get(event.chat_id):
                callback(await self._convert(event.message, chat))

        async def edited(event):
            if on_edit and (chat := by_id.get(event.chat_id)):
                on_edit(await self._convert(event.message, chat))

        async def deleted(event):
            if not on_delete:
                return
            if event.chat_id is None:
                on_delete(None, list(event.deleted_ids))
            elif event.chat_id in by_id:
                on_delete(utils.resolve_id(event.chat_id)[0], list(event.deleted_ids))

        for old in self._handlers:
            self.client.remove_event_handler(old)
        self._handlers = [handler, edited, deleted]
        self.client.add_event_handler(
            handler, events.NewMessage(chats=list(by_id), incoming=True))
        self.client.add_event_handler(edited, events.MessageEdited(chats=list(by_id)))
        # no chats filter: for ordinary groups the deletion comes without a chat
        self.client.add_event_handler(deleted, events.MessageDeleted())

    async def texts(self, chat_id: int, msg_ids: list[int]) -> dict[int, str | None]:
        """The current text of these messages (chat_id is the bare id); None: deleted.

        A request for waiting is not waited out here: the caller tries later.
        """
        chat = self._chats.get(chat_id)
        if chat is None:
            return {}
        found = await self.client.get_messages(chat.entity, ids=list(msg_ids))
        result = {}
        for msg_id, raw in zip(msg_ids, found):
            if raw is None or isinstance(raw, types.MessageEmpty):
                result[msg_id] = None
            else:
                result[msg_id] = getattr(raw, "message", "") or ""
        return result

    async def logged_in(self) -> bool:
        return await patiently(self.client.get_me) is not None

    async def account_name(self) -> str:
        return utils.get_display_name(await patiently(self.client.get_me))

    def closed(self) -> bool:
        """Telethon gave up (for example, the login was revoked from the phone)."""
        return not self.client.is_connected()

    def online(self) -> bool:
        sender = getattr(self.client, "_sender", None)
        check = getattr(sender, "_transport_connected", None)
        return self.client.is_connected() and (check() if check else True)
