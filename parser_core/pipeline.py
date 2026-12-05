"""The whole funnel: free filters, then the scheme's AI blocks one by one."""
import asyncio
import json
from dataclasses import asdict, dataclass

from .ai import AI, AIUnavailable
from .blocks import Answer, Block, answer_values, message_values, passes, render, title_of
from .config import BotConfig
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
    "stop_word": "Есть слово из списка «Игнорировать»",
    "ad_pattern": "Похоже на рекламу",
    "no_keywords": "Нет слов про ремонт и стройку",
    "ai_not_seeking": "Человек не ищет исполнителя",
    "ai_not_match": "Не подходит бригаде",
    "ai_dropped": "Отсеяла нейросеть",
    "pending_ai": "Ждёт проверки",
    "ai_late": "Не удалось проверить вовремя",
    "sent": "Заказ, прислан вам",
}


@dataclass
class Step:
    """One block's answer, kept in the journal."""

    block: str
    model: str
    answer: str
    fields: dict | None = None
    refused: bool = False


@dataclass
class Decision:
    reason: str  # a funnel reason code, or "pending_ai"
    detail: str = ""  # for "sent": the card's title
    steps: list[Step] | None = None
    journal_id: int | None = None
    values: dict | None = None  # the blocks' answers, for the card's marks


class Pipeline:
    def __init__(self, config: BotConfig, state: State, ai: AI | None = None,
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
            decision = await self._ask_ai(group)
        decision.journal_id = self.state.log(group, decision.reason, decision.detail,
                                             _verdict(decision), self.config.id)
        return decision

    async def recheck(self, group: Group, journal_id: int | None) -> Decision:
        """Repeats only the AI stages: the free filters already passed."""
        decision = await self._ask_ai(group)
        if decision.reason != "pending_ai":
            if journal_id is None:
                journal_id = self.state.log(group, decision.reason, decision.detail,
                                            _verdict(decision), self.config.id)
            else:
                self.state.relog(journal_id, decision.reason, decision.detail,
                                 _verdict(decision))
        decision.journal_id = journal_id
        return decision

    async def _ask_ai(self, group: Group) -> Decision:
        """Runs the blocks in order; a block whose conditions fail stops the message."""
        values = message_values(group, self.state.examples(self.config.id))
        answers: list[tuple[Block, Answer]] = []
        steps: list[Step] = []
        for number, block in enumerate(self.config.blocks, 1):
            try:
                answer = await self._retry(self.ai.ask, block, render(block.prompt, values))
            except AIUnavailable as e:
                return Decision("pending_ai", str(e))
            answers.append((block, answer))
            steps.append(Step(block.name, block.model, answer.text, answer.data, answer.refused))
            values |= answer_values(number, block, answer)
            ok, why = passes(block, answer)
            if not ok:
                return Decision("ai_dropped", f"блок {number} «{block.name}»: {why}", steps)
        answers_only = {k: v for k, v in values.items()
                        if k.startswith(("ответ блока", "блок "))}
        return Decision("sent", title_of(answers, group.text), steps, values=answers_only)

    async def _retry(self, call, *args):
        for delay in self.retry_delays:
            try:
                return await call(*args)
            except AIUnavailable:
                await asyncio.sleep(delay)
        return await call(*args)


def _verdict(decision: Decision) -> str | None:
    if decision.steps is None:
        return None
    return json.dumps([asdict(step) for step in decision.steps], ensure_ascii=False)
