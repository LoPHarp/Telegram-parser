"""The whole funnel: free filters, then the scheme's AI blocks one by one."""
import asyncio
import json
import time
from dataclasses import asdict, dataclass

from .ai import AI, AIBadAnswer, AIConfigError, AIUnavailable
from .blocks import (Answer, Block, answer_values, as_text, message_values, passes,
                     render_prompt, title_of)
from .config import BotConfig
from .filters import Filters
from .i18n import N_, tr
from .marks import ANSWER, FIELD, OWN
from .models import Group
from .state import State


# the journal in plain words
REASONS = {
    "service": N_("Служебное сообщение или бот"),
    "no_text": N_("Без текста"),
    "too_short": N_("Слишком короткое"),
    "duplicate": N_("Такое уже было"),
    "blacklist": N_("Автор в чёрном списке"),
    "stop_word": N_("Есть слово из списка «Игнорировать»"),
    "ad_pattern": N_("Похоже на рекламу"),
    "no_keywords": N_("Нет слов про ремонт и стройку"),
    "ai_not_seeking": N_("Человек не ищет исполнителя"),
    "ai_not_match": N_("Не подходит бригаде"),
    "ai_dropped": N_("Отсеяла нейросеть"),
    "pending_ai": N_("Ждёт проверки"),
    "ai_late": N_("Не удалось проверить вовремя"),
    "sent": N_("Заказ, прислан вам"),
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
    # (block number, ai.Call, passed or None for an answer in a wrong form) of the requests now
    calls: list | None = None
    from_block: int = 0  # the first block asked now (0: the free filters ran too)
    bad_model: str = ""  # with "pending_ai": this model answers, but not in the right form


class Pipeline:
    def __init__(self, config: BotConfig, state: State, ai: AI | None = None,
                 retry_delays: tuple[float, ...] = (2, 8, 30), clock=time.time):
        self.config = config
        self.state = state
        self.ai = ai
        self.filters = Filters(config, state)
        self.retry_delays = retry_delays
        self.clock = clock

    async def process(self, group: Group) -> Decision:
        """Decides on one message and writes the decision to the journal.

        "sent" means it passed every stage; the caller then hands it to the Outbox.
        """
        if dropped := self.filters.check(group):
            decision = Decision(*dropped)
        elif self.ai is None:
            decision = Decision("pending_ai", tr("ИИ не запускался"))
        else:
            decision = await self._ask_ai(group)
        decision.journal_id = self.state.log(group, decision.reason, decision.detail,
                                             _verdict(decision), self.config.id)
        self.state.track(self.config.id, group, decision.journal_id)
        self._save_calls(decision, "")
        return decision

    async def redo(self, group: Group, row, kind: str) -> Decision:
        """The message was edited, lost a part or got a continuation (kind "edit" or "glue").

        Only what may change is asked again: if a block stopped the message, the chain
        goes on from that block with the earlier answers kept; if it was an order, the last
        block is asked again to refresh the card. Anything else goes through the whole funnel.
        "pending_ai" is not written: the caller keeps the message for a retry.
        """
        start = self._resume_point(row)
        kept = json.loads(row["verdict"])[:start] if start else []
        if start is None:
            if dropped := self.filters.check(group):
                decision = Decision(*dropped)
            elif self.ai is None:
                decision = Decision("pending_ai", tr("ИИ не запускался"))
            else:
                decision = await self._ask_ai(group)
        else:
            decision = await self._ask_ai(group, start, kept)
        decision.journal_id = row["id"]
        self._save_calls(decision, kind)
        if decision.reason != "pending_ai":
            self.state.rewrite(row["id"], group, decision.reason, decision.detail,
                               _verdict(decision))
            self.state.add_change(int(self.clock()), self.config.id, row["id"], kind,
                                  row["reason"], decision.reason, decision.from_block)
        self.state.track(self.config.id, group, row["id"])
        return decision

    def keep(self, group: Group, row, kind: str) -> dict[str, str]:
        """An order's text changed, but the AI is not asked: only the text is replaced.

        Returns the blocks' earlier answers for the card's marks.
        """
        self.state.rewrite(row["id"], group, row["reason"], row["detail"], row["verdict"])
        self.state.track(self.config.id, group, row["id"])
        self.state.add_change(int(self.clock()), self.config.id, row["id"], kind,
                              row["reason"], row["reason"])  # no block: nothing was asked
        values = {}
        for number, step in enumerate(json.loads(row["verdict"] or "[]"), 1):
            values[ANSWER.format(number)] = step["answer"]
            for name, value in (step.get("fields") or {}).items():
                values[FIELD.format(number, name)] = as_text(value)
        return values

    def _resume_point(self, row) -> int | None:
        """From which block (counting from 0) to ask again; None: the whole funnel."""
        if row["reason"] not in ("ai_dropped", "sent") or not row["verdict"]:
            return None
        steps, blocks = json.loads(row["verdict"]), self.config.blocks
        if not steps or len(steps) > len(blocks):
            return None
        for step, block in zip(steps, blocks):
            if step["block"] != block.name or step["model"] != block.model:
                return None  # the chain was changed since: ask everything again
        if row["reason"] == "sent":
            return len(blocks) - 1 if len(steps) == len(blocks) else None
        return len(steps) - 1  # the block that stopped it

    def _save_calls(self, decision: Decision, rerun: str) -> None:
        prices = getattr(self.ai, "prices", None)
        for number, call, passed in decision.calls or ():
            self.state.add_call(int(self.clock()), self.config.id, decision.journal_id, number,
                                call, call.cost(prices), bool(passed),
                                "bad" if passed is None else rerun)

    async def recheck(self, group: Group, journal_id: int | None) -> Decision:
        """Repeats only the AI stages: the free filters already passed."""
        decision = await self._ask_ai(group)
        if decision.reason != "pending_ai":
            if journal_id is None:
                journal_id = self.state.log(group, decision.reason, decision.detail,
                                            _verdict(decision), self.config.id)
                self.state.track(self.config.id, group, journal_id)
            else:
                self.state.relog(journal_id, decision.reason, decision.detail,
                                 _verdict(decision))
        decision.journal_id = journal_id
        self._save_calls(decision, "")
        return decision

    async def _ask_ai(self, group: Group, start: int = 0, kept: list[dict] = ()) -> Decision:
        """Runs the blocks in order; a block whose conditions fail stops the message.

        start, kept: the first blocks are not asked; their earlier answers (journal steps)
        are used as they are.
        """
        values = message_values(group, self.state.examples(self.config.id))
        answers: list[tuple[Block, Answer]] = []
        steps: list[Step] = []
        calls: list = []
        for number, block in enumerate(self.config.blocks, 1):
            if number <= start:
                old = kept[number - 1]
                answer = Answer(old["answer"], old.get("fields"), old.get("refused", False))
            else:
                bad: list = []
                try:
                    answer = await self._ask(block, render_prompt(block.prompt, values), bad)
                except AIUnavailable as e:
                    calls += [(number, call, None) for call in bad]
                    return Decision("pending_ai", str(e), calls=calls, from_block=start + 1,
                                    bad_model=getattr(e, "model", ""))
                except AIConfigError:  # the caller keeps the message; what was paid is counted
                    self._save_calls(Decision("", calls=[(n, c, None) for n, c, _ in calls]), "")
                    raise
                calls += [(number, call, None) for call in bad]
            answers.append((block, answer))
            steps.append(Step(block.name, block.model, answer.text, answer.data, answer.refused))
            values |= answer_values(number, block, answer)
            ok, why = passes(block, answer)
            if number > start and answer.call is not None:
                calls.append((number, answer.call, ok))
            if not ok:
                return Decision("ai_dropped", tr("блок {} «{}»: {}", number, block.name, why),
                                steps, calls=calls, from_block=start + 1)
        answers_only = {k: v for k, v in values.items()
                        if k.startswith(OWN)}
        return Decision("sent", title_of(answers, group.text), steps, values=answers_only,
                        calls=calls, from_block=start + 1)

    async def _ask(self, block: Block, prompt: str, bad: list) -> Answer:
        """Repeats what failed for a while. bad: gets the calls that were paid for nothing."""
        delays, repeated = list(self.retry_delays), False
        while True:
            try:
                return await self.ai.ask(block, prompt)
            except AIBadAnswer as e:  # every try costs money: only one more
                if e.call is not None:
                    bad.append(e.call)
                if repeated:
                    raise
                repeated = True
            except AIUnavailable:
                if not delays:
                    raise
                await asyncio.sleep(delays.pop(0))


def _verdict(decision: Decision) -> str | None:
    if decision.steps is None:
        return None
    return json.dumps([asdict(step) for step in decision.steps], ensure_ascii=False)
