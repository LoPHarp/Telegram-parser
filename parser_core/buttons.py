"""Receives presses of «Не заказ» and «Реклама» by long polling."""
import asyncio
import logging

from .bot import Bot, BotError, BotUnavailable
from .i18n import N_, tr
from .state import State

KINDS = {"no": N_("не заказ"), "ad": N_("реклама")}
ANSWERS = {"no": N_("Отмечено: не заказ"), "ad": N_("Отмечено: реклама")}
log = logging.getLogger(__name__)


def _can_block(card) -> bool:
    """A post signed by the chat itself has no author: blocking it would mute the whole chat."""
    return card["author_id"] not in (None, f"channel{card['chat_id']}")


class Buttons:
    """One per Telegram bot token: several of our bots may share a token.

    chat_for(bot_id) tells which chat that bot's cards go to (None: not ours).
    """

    def __init__(self, bot: Bot, state: State, chat_for, outboxes=(),
                 on_mark=lambda card, kind: None, on_poll=lambda: None):
        self.bot = bot
        self.state = state
        self.chat_for = chat_for
        self.outboxes = list(outboxes)
        self.on_mark = on_mark
        self.on_poll = on_poll  # the bot answered
        self.offset = 0

    async def listen(self, pause: float = 5) -> None:
        """Runs until cancelled. Also retries cards that are still waiting."""
        while True:
            try:
                for outbox in self.outboxes:
                    await outbox.flush()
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
                raise BotError(
                    tr("Этим ботом уже пользуется другая запущенная программа"), 409
                ) from e
            raise
        for update in updates:
            await self.handle(update)
            self.offset = update["update_id"] + 1

    async def handle(self, update: dict) -> None:
        if not (query := update.get("callback_query")):
            return
        kind, _, number = query.get("data", "").partition(":")
        card = self.state.card(int(number)) if kind in KINDS and number.isdigit() else None
        # only presses from the chat this card's bot sends to
        chat = query.get("message", {}).get("chat", {}).get("id")
        if card and (chat is None or chat != self.chat_for(card["bot_id"])):
            return
        if not card and chat is None:
            return
        blocked = False
        if card:
            self.state.mark(card["id"], kind)
            if blocked := kind == "ad" and _can_block(card):
                self.state.block(card["author_id"], card["author_name"] or "")
            self.state.commit()
            self.on_mark(card, KINDS[kind])
        text = tr(ANSWERS[kind]) if card else tr("Эта карточка уже не найдена")
        if card and blocked:
            text += tr(". Автора больше не покажу")
        try:
            await self.bot.call("answerCallbackQuery",
                                {"callback_query_id": query["id"], "text": text})
        except BotError:
            pass  # too old to answer; the mark is already saved
