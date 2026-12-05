"""Sends cards and keeps the ones that could not be sent yet."""
import asyncio
import json
import logging
import time
from collections.abc import Sequence

from .bot import Bot, BotError, BotUnavailable
from .cards import build_card, keyboard
from .models import Group
from .state import State

log = logging.getLogger(__name__)


class Outbox:
    def __init__(self, bot: Bot, state: State, chat_id: int, max_photos: int = 5,
                 bot_id: str = ""):
        self.bot = bot
        self.state = state
        self.chat_id = chat_id
        self.max_photos = max_photos
        self.bot_id = bot_id  # whose cards these are
        self._lock = asyncio.Lock()  # a retry must not send a card that is on its way

    async def deliver(self, group: Group, title: str, photos: Sequence[bytes] = (),
                      missed: bool = False, mark: str = "") -> bool:
        """Saves the card first, so it survives a lost connection. True if it went out."""
        async with self._lock:
            card_id = self.state.add_card(group, json.dumps(build_card(group, title, missed)),
                                          self.bot_id)
            if mark:
                self.state.mark(card_id, mark)
            self.state.commit()
            return await self._send(card_id, photos)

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

    async def _send(self, card_id: int, photos: Sequence[bytes]) -> bool:
        parts = json.loads(self.state.card(card_id)["parts"])
        reply_to = await self._send_photos(list(photos)[:self.max_photos])
        try:
            for number, part in enumerate(parts):
                params = {"chat_id": self.chat_id, "text": part, "parse_mode": "HTML",
                          "link_preview_options": {"is_disabled": True}}
                if number == 0 and reply_to:
                    params["reply_parameters"] = {"message_id": reply_to,
                                                  "allow_sending_without_reply": True}
                if number == len(parts) - 1:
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
                    "sendPhoto", {"chat_id": self.chat_id, "disable_notification": True},
                    files={"photo": files["p0"]}, timeout=60)
                return result["message_id"]
            media = [{"type": "photo", "media": f"attach://{name}"} for name in files]
            result = await self.bot.call(
                "sendMediaGroup",
                {"chat_id": self.chat_id, "media": media, "disable_notification": True},
                files=files, timeout=60)
            return result[0]["message_id"]
        except (BotError, BotUnavailable):
            return None
