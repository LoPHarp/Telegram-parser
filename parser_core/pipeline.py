"""The whole funnel: free filters, then Haiku, then Sonnet."""
import asyncio
from dataclasses import dataclass

from .ai import AI, AIUnavailable, Verdict
from .config import Config
from .filters import Filters
from .models import Group
from .state import State


# the journal in plain words
REASONS = {
    "service": "Служебное сообщение или бот",
    "no_text": "Без текста",
    "too_short": "Слишком короткое",
    "duplicate": "Такое уже было",
    "blacklist": "Автор в чёрном списке",
    "ad_pattern": "Похоже на рекламу",
    "no_keywords": "Нет слов про ремонт и стройку",
    "ai_not_seeking": "Человек не ищет исполнителя",
    "ai_not_match": "Не подходит бригаде",
    "pending_ai": "Ждёт проверки",
    "sent": "Заказ, прислан вам",
}


@dataclass
class Decision:
    reason: str  # a funnel reason code, or "pending_ai"
    detail: str = ""
    verdict: Verdict | None = None


class Pipeline:
    def __init__(self, config: Config, state: State, ai: AI | None = None,
                 retry_delays: tuple[float, ...] = (2, 8, 30)):
        self.config = config
        self.state = state
        self.ai = ai
        self.filters = Filters(config, state)
        self.retry_delays = retry_delays

    async def process(self, group: Group) -> Decision:
        """Decides on one message and writes the decision to the journal.

        "sent" means it passed every stage; the caller then hands it to the Outbox.
        """
        if dropped := self.filters.check(group):
            decision = Decision(*dropped)
        elif self.ai is None:
            decision = Decision("pending_ai", "ИИ не запускался")
        else:
            decision = await self._ask_ai(group.text)
        self.state.log(group, decision.reason, decision.detail)
        return decision

    async def recheck(self, group: Group) -> Decision:
        """Repeats only the AI stages: the free filters already passed."""
        decision = await self._ask_ai(group.text)
        if decision.reason != "pending_ai":
            self.state.log(group, decision.reason, decision.detail)
        return decision

    async def _ask_ai(self, text: str) -> Decision:
        try:
            if not await self._retry(self.ai.seeking, text):
                return Decision("ai_not_seeking")
            verdict = await self._retry(self.ai.assess, text, self.state.examples())
        except AIUnavailable as e:
            return Decision("pending_ai", str(e))
        if verdict.refused:
            return Decision("ai_not_match", "модель отказалась отвечать", verdict)
        if not verdict.match or verdict.confidence < self.config.sonnet_min_confidence:
            return Decision("ai_not_match", f"уверенность {verdict.confidence:.2f}", verdict)
        return Decision("sent", verdict.title, verdict)

    async def _retry(self, call, *args):
        for delay in self.retry_delays:
            try:
                return await call(*args)
            except AIUnavailable:
                await asyncio.sleep(delay)
        return await call(*args)
