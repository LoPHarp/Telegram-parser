"""Listens to the chats of all bots, catches up after a break, and feeds each bot's funnel."""
import asyncio
import collections
import json
import time
from dataclasses import dataclass

from .ai import AIConfigError
from .bot import BotError
from .config import BotConfig, Config
from .delivery import Outbox
from .models import Group, Message
from .pipeline import REASONS, Decision, Pipeline
from .splicer import Splicer
from .state import State

SLEEP_GAP = 120  # a one-second pause that took this long means the computer slept
LOGIN_LOST = "Вход слетел. Выполните: python -m parser_core login"


class LoginLost(ValueError):
    """The reading account has to log in again."""


class NoChats(ValueError):
    """Nothing to listen to."""


@dataclass
class BotRun:
    """A working bot: its settings, its funnel and where its cards go."""

    config: BotConfig
    pipeline: Pipeline
    outbox: Outbox

    def listens(self, bare_chat_id: int, topic_id: int | None = None) -> bool:
        for chat in self.config.chats:
            if _bare(chat) == bare_chat_id:
                topics = self.config.topics.get(str(chat))
                return not topics or topic_id is None or topic_id in topics
        return False


class Live:
    def __init__(self, config: Config, state: State, source, bots: list[BotRun],
                 say=print, chat_pause: float = 1.5, clock=time.time,
                 on_event=lambda kind, data=None: None):
        self.config = config
        self.state = state
        self.source = source
        self.bots = {run.config.id: run for run in bots}
        self.say = say
        self.chat_pause = chat_pause
        self.clock = clock
        self.on_event = on_event  # "online", "offline", "message", "decision", "problem", "ok"
        self.stopping = False
        self.splicer = Splicer(config.splice_quiet_seconds, config.splice_max_seconds)
        self.queue: collections.deque[Group] = collections.deque()
        self.chats: list = []
        self.known: list = []  # every chat of the account
        self._inflight: set[tuple] = set()  # received, not yet decided
        self._missed: set[tuple] = set()
        self._buffer: list[Message] | None = None  # live messages during a catch-up
        self._skew = 0.0  # this computer's clock minus Telegram's

    def wanted(self) -> set[int]:
        """Every chat some bot listens to."""
        return {chat for run in self.bots.values() for chat in run.config.chats}

    async def start(self) -> None:
        wanted = self.wanted()
        self.chats = [c for c in await self.all_chats() if c.id in wanted]
        if not self.chats:
            raise NoChats("Не выбраны чаты. Выполните: python -m parser_core chats")
        if len(self.chats) < len(wanted):
            self.say(f"Часть чатов не найдена: {len(wanted) - len(self.chats)} "
                     "(аккаунт из них вышел?)")
        self._buffer = []  # keep live messages until older ones are in
        self.source.listen(self.chats, self.on_live)
        await self.catch_up()

    async def all_chats(self) -> list:
        self.known = await self.source.chats()
        return self.known

    async def change_chats(self) -> None:
        """Applies a new list of chats without stopping."""
        wanted, before = self.wanted(), {c.id for c in self.chats}
        for chat_id in before - wanted:
            self.state.forget_chat(_bare(chat_id))
        if wanted - {c.id for c in self.known}:  # joined after the start
            await self.all_chats()
        self.chats = [c for c in self.known if c.id in wanted]
        self.source.listen(self.chats, self.on_live)
        for chat in self.chats:
            if chat.id not in before:
                await self._catch_up_chat(chat)
        self.state.commit()

    def on_live(self, message: Message) -> None:
        self.on_event("message", message.date)
        self._skew = self.clock() - message.date
        if self._buffer is not None:
            self._buffer.append(message)
        else:
            self.receive(message)

    def receive(self, message: Message, missed: bool = False) -> None:
        key = (message.chat_id, message.msg_id)
        if key in self._inflight or self.state.is_seen(*key):
            return
        self._inflight.add(key)
        if missed:
            self._missed.add(key)
        self.queue.extend(self.splicer.add(message))

    async def catch_up(self) -> None:
        if self._buffer is None:
            self._buffer = []
        try:
            for number, chat in enumerate(self.chats):
                if number:
                    await asyncio.sleep(self.chat_pause)
                try:
                    await self._catch_up_chat(chat)
                except Exception as e:  # one broken chat must not stop the rest
                    self.say(f"Не получилось прочитать «{chat.title}»: {type(e).__name__}")
        finally:
            buffered, self._buffer = self._buffer, None
            for message in buffered:
                self.receive(message)

    async def _catch_up_chat(self, chat) -> None:
        bare = _bare(chat.id)
        last = self.state.last_id(bare)
        hours = [run.config.catch_up_hours for run in self.bots.values()
                 if run.listens(bare) and run.config.catch_up]
        if last is None or not hours:  # a new chat: history is not touched
            self.state.set_last_id(bare, await self.source.latest_id(chat))
            self.state.commit()
            return
        since = self.clock() - max(hours) * 3600
        missed = await self.source.messages_after(chat, last, since)
        for message in missed:
            self.receive(message, missed=True)
        if missed:
            self.say(f"«{chat.title}»: пропущенных сообщений {len(missed)}")

    async def step(self) -> None:
        """One turn of the main loop: finish what is ready, retry one waiting message."""
        self.queue.extend(self.splicer.flush_due(int(self.clock() - self._skew)))
        while self.queue and not self.stopping:
            await self._handle(self.queue.popleft())
        if not self.stopping:
            await self._retry_one()

    async def run(self) -> None:
        await self.start()
        self.on_event("online")
        self.say(f"Работаю, слушаю чатов: {len(self.chats)}. Выход: Ctrl+C.")
        online, hour = True, 0
        while not self.stopping:
            await self.step()
            if self.clock() - hour > 3600:
                hour = self.clock()
                keep = max((r.config.duplicate_hours for r in self.bots.values()), default=24)
                self.state.purge_hashes(int(hour) - keep * 3600)
                self.state.purge_seen()
                self.state.commit()
                if online and not await self.source.logged_in():
                    raise LoginLost(LOGIN_LOST)
            before = self.clock()
            await asyncio.sleep(1)
            slept = self.clock() - before > SLEEP_GAP
            if self.source.closed():
                raise ConnectionError("Telegram connection is closed")
            was_online, online = online, self.source.online()
            if was_online and not online:
                self.on_event("offline")
                self.say("Нет связи с Telegram, жду.")
            elif online and (slept or not was_online):
                self.on_event("online")
                self.say("Связь вернулась, проверяю пропущенное.")
                await self.catch_up()

    async def _handle(self, group: Group) -> None:
        keys = [(m.chat_id, m.msg_id) for m in group.messages]
        missed = any(key in self._missed for key in keys)
        downloads: dict = {}  # downloaded once, even if several schemes send the card
        for run in list(self.bots.values()):  # a started group is finished for every bot
            if not run.listens(group.first.chat_id, group.first.topic_id) or (
                    missed and not self._wants_missed(
                    run, group)):
                continue
            try:
                decision = await run.pipeline.process(group)
            except AIConfigError as e:
                decision = Decision("pending_ai", str(e))
                decision.journal_id = self.state.log(group, decision.reason, decision.detail,
                                                     bot_id=run.config.id)
                self.on_event("problem", ("ai", e))
                self.say(f"Проверьте ключ Anthropic и баланс: {e}")
            if decision.reason == "pending_ai":
                self.state.add_retry(_pack(group, missed), int(self.clock()) + 60,
                                     decision.journal_id, run.config.id)
            self._report(run, group, decision)
            if decision.reason == "sent":
                files = await self._attachments(run, group, downloads)
                await self._deliver(run, group, decision, missed, files)
            self.state.commit()
        self._finish(keys)

    def _wants_missed(self, run: BotRun, group: Group) -> bool:
        hours = run.config.catch_up_hours * 3600
        return run.config.catch_up and self.clock() - group.last_date <= hours

    def _finish(self, keys: list[tuple]) -> None:
        for chat_id, msg_id in keys:
            self.state.mark_seen(chat_id, msg_id)
            self._inflight.discard((chat_id, msg_id))
            self._missed.discard((chat_id, msg_id))
        chat_id = keys[0][0]
        done = max(msg_id for _, msg_id in keys)
        # never move past a message that is still waiting in the splicer or the queue
        waiting = [m for c, m in self._inflight if c == chat_id]
        if waiting:
            done = min(done, min(waiting) - 1)
        if done > (self.state.last_id(chat_id) or 0):
            self.state.set_last_id(chat_id, done)
        self.state.commit()

    async def _retry_one(self) -> None:
        """A message that the AI could not check is tried again, less and less often."""
        now = int(self.clock())
        if not (row := self.state.due_retry(now)):
            return
        group, missed = _unpack(row["payload"])
        run = self.bots.get(row["bot_id"])
        if run is None:  # the bot is switched off: try again later
            self.state.postpone_retry(row["id"], now + 1800)
            self.state.commit()
            return
        if now - group.last_date > run.config.catch_up_hours * 3600:
            if row["journal_id"] is not None:
                self.state.relog(row["journal_id"], "ai_late")
            self.state.drop_retry(row["id"])
        else:
            try:
                decision = await run.pipeline.recheck(group, row["journal_id"])
            except AIConfigError as e:
                decision = Decision("pending_ai", str(e))
                self.on_event("problem", ("ai", e))
            if decision.reason == "pending_ai":
                pause = min(60 * 2 ** row["attempts"], 1800)
                self.state.postpone_retry(row["id"], now + pause)
            else:
                self.state.drop_retry(row["id"])
                self._report(run, group, decision)
                if decision.reason == "sent":
                    files = await self._attachments(run, group, {})
                    await self._deliver(run, group, decision, missed, files)
        self.state.commit()

    async def _attachments(self, run: BotRun, group: Group, downloads: dict) -> list:
        """What this scheme's card shows above it: photos, animations, files."""
        card = run.config.card
        wanted = (run.config.max_photos if card.photos else 0, 3 if card.gifs else 0,
                  3 if card.files else 0)
        if not any(m.has_media for m in group.messages) or not any(wanted):
            return []
        if wanted not in downloads:
            try:
                downloads[wanted] = await self.source.attachments(
                    group.first.chat_id, group.msg_ids, *wanted)
            except Exception as e:  # the card matters more than its pictures
                self.say(f"Вложения не скачались: {type(e).__name__}")
                downloads[wanted] = []
        return downloads[wanted]

    async def _deliver(self, run: BotRun, group: Group, decision: Decision, missed: bool,
                       files: list) -> None:
        try:
            if not await run.outbox.deliver(group, decision.detail, files, missed,
                                            extra=decision.values):
                self.say("Нет связи с ботом, карточка отправится позже.")
        except BotError as e:
            self.on_event("problem", ("bot", (run.config.id, e)))
            self.say(f"Бот не смог отправить карточку: {e}")

    def _report(self, run: BotRun, group: Group, decision: Decision) -> None:
        if decision.reason in ("sent", "ai_dropped"):
            self.on_event("ok", "ai")
        self.on_event("decision", (run.config.id, decision.reason))
        text = " ".join(group.text.split())[:50]
        clock = time.strftime("%H:%M", time.localtime(group.last_date))
        self.say(f"{clock} «{group.first.chat_title}» → {run.config.name} | "
                 f"{REASONS.get(decision.reason, decision.reason)}: {text}")


def _bare(marked_id: int) -> int:
    text = str(marked_id)
    if text.startswith("-100"):
        return int(text[4:])
    return abs(marked_id)


def _pack(group: Group, missed: bool) -> str:
    return json.dumps({"missed": missed, "group": group.pack()}, ensure_ascii=False)


def _unpack(payload: str) -> tuple[Group, bool]:
    data = json.loads(payload)
    return Group.unpack(data["group"]), data["missed"]
