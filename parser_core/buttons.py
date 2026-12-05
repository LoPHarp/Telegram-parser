"""Receives presses of «Не заказ» and «Реклама» by long polling."""
import asyncio
import logging

from .bot import Bot, BotError, BotUnavailable
from .delivery import Outbox
from .state import State

KINDS = {"no": "не заказ", "ad": "реклама"}
ANSWERS = {"no": "Отмечено: не заказ", "ad": "Отмечено: реклама"}
log = logging.getLogger(__name__)


def _can_block(card) -> bool:
    """A post signed by the chat itself has no author: blocking it would mute the whole chat."""
    return card["author_id"] not in (None, f"channel{card['chat_id']}")


class Buttons:
    def __init__(self, bot: Bot, state: State, chat_id: int, outbox: Outbox | None = None,
                 on_mark=lambda card, kind: None, on_poll=lambda: None):
        self.bot = bot
        self.state = state
        self.chat_id = chat_id
        self.outbox = outbox
        self.on_mark = on_mark
        self.on_poll = on_poll  # the bot answered
        self.offset = 0

    async def listen(self, pause: float = 5) -> None:
        """Runs until cancelled. Also retries cards that are still waiting."""
        while True:
            try:
                if self.outbox:
                    await self.outbox.flush()
                await self.poll()
                self.on_poll()
            except BotUnavailable as e:
                log.warning("bot unavailable: %s", e)
                await asyncio.sleep(pause)

    async def poll(self, timeout: int = 30) -> None:
        try:
            updates = await self.bot.call(
                "getUpdates", {"offset": self.offset, "timeout": timeout,
                               "allowed_updates": ["callback_query"]}, timeout=timeout + 10)
        except BotError as e:
            if e.code == 409:
                raise BotError("Этим ботом уже пользуется другая запущенная программа", 409) from e
            raise
        for update in updates:
            await self.handle(update)
            self.offset = update["update_id"] + 1

    async def handle(self, update: dict) -> None:
        if not (query := update.get("callback_query")):
            return
        # only presses from the chat the cards go to
        if query.get("message", {}).get("chat", {}).get("id") != self.chat_id:
            return
        kind, _, number = query.get("data", "").partition(":")
        card = self.state.card(int(number)) if kind in KINDS and number.isdigit() else None
        blocked = False
        if card:
            self.state.mark(card["id"], kind)
            if blocked := kind == "ad" and _can_block(card):
                self.state.block(card["author_id"], card["author_name"] or "")
            self.state.commit()
            self.on_mark(card, KINDS[kind])
        text = ANSWERS.get(kind) if card else "Эта карточка уже не найдена"
        if card and blocked:
            text += ". Автора больше не покажу"
        try:
            await self.bot.call("answerCallbackQuery",
                                {"callback_query_id": query["id"], "text": text})
        except BotError:
            pass  # too old to answer; the mark is already saved
