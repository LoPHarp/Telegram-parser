"""Sends cards and keeps the ones that could not be sent yet."""
import asyncio
import json
import logging
import time
from collections.abc import Sequence

from .bot import Bot, BotError, BotUnavailable
from .cards import MOVED_HEAD, CardSettings, build_card, keyboard, with_head
from .models import Attachment, Group
from .state import State

log = logging.getLogger(__name__)


class Outbox:
    def __init__(self, bot: Bot, state: State, chat_id: int, max_photos: int = 5,
                 bot_id: str = "", config=None):
        self.bot = bot
        self.state = state
        self.chat_id = chat_id
        self.max_photos = max_photos
        self.bot_id = bot_id  # whose cards these are
        self.config = config  # the scheme: its card's look; None means the usual card
        self._lock = asyncio.Lock()  # a retry must not send a card that is on its way

    @property
    def card(self) -> CardSettings:
        return self.config.card if self.config is not None else CardSettings()

    def _where(self) -> dict:
        """The chat, and the topic in a group with topics."""
        place = {"chat_id": self.chat_id}
        if self.config is not None and self.config.bot_thread_id:
            place["message_thread_id"] = self.config.bot_thread_id
        return place

    async def deliver(self, group: Group, title: str, attachments: Sequence = (),
                      missed: bool = False, mark: str = "",
                      extra: dict[str, str] | None = None, journal_id: int | None = None,
                      head: str = "") -> bool:
        """Saves the card first, so it survives a lost connection. True if it went out.

        attachments: Attachment objects (bytes alone are photos). extra: the blocks' answers
        for the template's marks. journal_id: so that an edit of the message finds its card.
        """
        parts = build_card(group, title, missed, self.card.template, extra, head)
        async with self._lock:
            card_id = self.state.add_card(group, json.dumps(parts), self.bot_id, journal_id,
                                          title)
            if mark:
                self.state.mark(card_id, mark)
            self.state.commit()
            return await self._send(card_id, attachments)

    async def flush(self) -> int:
        """Retries unsent cards, oldest first. Their photos are not kept."""
        sent = 0
        async with self._lock:
            for card_id in self.state.unsent_cards(self.bot_id):
                try:
                    if not await self._send(card_id, ()):
                        break  # no connection: the others would fail too
                    sent += 1
                except BotError as e:  # this card is refused; do not hold the rest
                    log.warning("card %s not sent: %s", card_id, e)
        return sent

    async def _send(self, card_id: int, attachments: Sequence) -> bool:
        parts = json.loads(self.state.card(card_id)["parts"])
        items = [a if isinstance(a, Attachment) else Attachment("photo", a) for a in attachments]
        photos = [a.data for a in items if a.kind == "photo"][:self.max_photos]
        reply_to = await self._send_photos(photos)
        for item in items:
            if item.kind in ("gif", "file"):
                sent = await self._send_file(item)
                reply_to = reply_to or sent
        ids = []
        try:
            for number, part in enumerate(parts):
                params = {**self._where(), "text": part, "parse_mode": "HTML",
                          "link_preview_options": {"is_disabled": True}}
                if number == 0 and reply_to:
                    params["reply_parameters"] = {"message_id": reply_to,
                                                  "allow_sending_without_reply": True}
                if number == len(parts) - 1 and self.card.buttons:
                    params["reply_markup"] = keyboard(card_id)
                result = await self.bot.call("sendMessage", params)
                if isinstance(result, dict) and "message_id" in result:
                    ids.append(result["message_id"])
        except BotUnavailable:
            return False
        self.state.mark_card_sent(card_id, int(time.time()))
        if len(ids) == len(parts):
            self.state.set_card_messages(card_id, self.chat_id, ids)
        self.state.commit()
        return True

    async def refresh(self, card_id: int, group: Group, title: str,
                      extra: dict[str, str] | None = None, head: str = "",
                      missed: bool | str = False) -> bool:
        """Rebuilds a card after the message changed and edits it in Telegram.

        A card that has not gone out yet just goes out in the new form. If the new card
        needs another number of messages, the old one says so and the new one is sent.
        False: Telegram could not be reached or refused; the card stays as it was there.
        """
        parts = build_card(group, title, missed, self.card.template, extra, head)
        async with self._lock:
            row = self.state.card(card_id)
            self.state.update_card(card_id, group, json.dumps(parts), title)
            self.state.commit()
            if row["sent_at"] is None:
                return True  # flush() sends it as it is now
            ids = json.loads(row["tg_ids"] or "[]")
            if not ids:
                return False  # sent by an older version: where it is, is unknown
            if len(ids) == len(parts):
                return await self._edit(card_id, row["tg_chat"], ids, parts)
            old = json.loads(row["parts"])
            if not await self._edit(card_id, row["tg_chat"], ids[:1],
                                    with_head(old, MOVED_HEAD)[:1], buttons=False):
                return False
            return await self._send(card_id, ())

    async def show_deleted(self, card_id: int, head: str) -> bool:
        """The message is gone: the card gets a line on top and keeps its text."""
        async with self._lock:
            row = self.state.card(card_id)
            parts = with_head(json.loads(row["parts"]), head)
            self.state.update_card(card_id, None, json.dumps(parts), row["title"])
            self.state.commit()
            ids = json.loads(row["tg_ids"] or "[]")
            if row["sent_at"] is None or len(ids) != len(parts):
                return row["sent_at"] is None
            return await self._edit(card_id, row["tg_chat"], ids[:1], parts[:1],
                                    buttons=len(ids) == 1)

    async def _edit(self, card_id: int, chat: int, ids: list[int], parts: list[str],
                    buttons: bool = True) -> bool:
        """Edits the card's messages; the last one keeps its buttons."""
        try:
            for number, (message_id, part) in enumerate(zip(ids, parts)):
                params = {"chat_id": chat, "message_id": message_id, "text": part,
                          "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}
                if buttons and number == len(parts) - 1 and self.card.buttons:
                    params["reply_markup"] = keyboard(card_id)
                try:
                    await self.bot.call("editMessageText", params)
                except BotError as e:
                    if "not modified" not in str(e):
                        raise
        except BotUnavailable:
            return False
        except BotError as e:  # the card was deleted in the chat, and the like
            log.warning("card %s not edited: %s", card_id, e)
            return False
        return True

    async def _send_photos(self, photos: list[bytes]) -> int | None:
        """Silently sends the photos. Failure is not a reason to lose the card."""
        if not photos:
            return None
        files = {f"p{i}": (f"p{i}.jpg", data) for i, data in enumerate(photos)}
        try:
            if len(photos) == 1:  # an album needs at least two
                result = await self.bot.call(
                    "sendPhoto", {**self._where(), "disable_notification": True},
                    files={"photo": files["p0"]}, timeout=60)
                return result["message_id"]
            media = [{"type": "photo", "media": f"attach://{name}"} for name in files]
            result = await self.bot.call(
                "sendMediaGroup",
                {**self._where(), "media": media, "disable_notification": True},
                files=files, timeout=60)
            return result[0]["message_id"]
        except (BotError, BotUnavailable):
            return None

    async def _send_file(self, item: Attachment) -> int | None:
        """An animation or a file, silently. Failure is not a reason to lose the card."""
        method, field = ("sendAnimation", "animation") if item.kind == "gif" else \
            ("sendDocument", "document")
        try:
            result = await self.bot.call(
                method, {**self._where(), "disable_notification": True},
                files={field: (item.name or field, item.data)}, timeout=120)
            return result["message_id"]
        except (BotError, BotUnavailable):
            return None
