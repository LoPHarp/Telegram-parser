"""Sends cards and keeps the ones that could not be sent yet."""
import asyncio
import json
import logging
import time
from collections.abc import Sequence

from .bot import Bot, BotError, BotUnavailable
from .cards import CardSettings, build_card, keyboard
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
                      extra: dict[str, str] | None = None) -> bool:
        """Saves the card first, so it survives a lost connection. True if it went out.

        attachments: Attachment objects (bytes alone are photos). extra: the blocks' answers
        for the template's marks.
        """
        parts = build_card(group, title, missed, self.card.template, extra)
        async with self._lock:
            card_id = self.state.add_card(group, json.dumps(parts), self.bot_id)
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
        try:
            for number, part in enumerate(parts):
                params = {**self._where(), "text": part, "parse_mode": "HTML",
                          "link_preview_options": {"is_disabled": True}}
                if number == 0 and reply_to:
                    params["reply_parameters"] = {"message_id": reply_to,
                                                  "allow_sending_without_reply": True}
                if number == len(parts) - 1 and self.card.buttons:
                    params["reply_markup"] = keyboard(card_id)
                await self.bot.call("sendMessage", params)
        except BotUnavailable:
            return False
        self.state.mark_card_sent(card_id, int(time.time()))
        self.state.commit()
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
