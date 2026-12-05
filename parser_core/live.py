"""Listens to the chosen chats, catches up after a break, and feeds the funnel."""
import asyncio
import collections
import json
import time

from .ai import AIConfigError
from .bot import BotError
from .config import Config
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


class Live:
    def __init__(self, config: Config, state: State, source, pipeline: Pipeline,
                 outbox: Outbox, say=print, chat_pause: float = 1.5, clock=time.time,
                 on_event=lambda kind, data=None: None):
        self.config = config
        self.state = state
        self.source = source
        self.pipeline = pipeline
        self.outbox = outbox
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

    async def start(self) -> None:
        wanted = set(self.config.chats)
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
        wanted, before = set(self.config.chats), {c.id for c in self.chats}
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
        if last is None or not self.config.catch_up:  # a new chat: history is not touched
            self.state.set_last_id(bare, await self.source.latest_id(chat))
            self.state.commit()
            return
        since = self.clock() - self.config.catch_up_hours * 3600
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
                self.state.purge_hashes(int(hour) - self.config.duplicate_hours * 3600)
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
        try:
            decision = await self.pipeline.process(group)
        except AIConfigError as e:
            decision = Decision("pending_ai", str(e))
            decision.journal_id = self.state.log(group, decision.reason, decision.detail)
            self.on_event("problem", ("ai", e))
            self.say(f"Проверьте ключ Anthropic и баланс: {e}")
        if decision.reason == "pending_ai":
            self.state.add_retry(_pack(group, missed), int(self.clock()) + 60,
                                 decision.journal_id)
        self._report(group, decision)
        if decision.reason == "sent":
            await self._deliver(group, decision.verdict.title, missed)
        self._finish(keys)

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
        if now - group.last_date > self.config.catch_up_hours * 3600:
            if row["journal_id"] is not None:
                self.state.relog(row["journal_id"], "ai_late")
            self.state.drop_retry(row["id"])
        else:
            try:
                decision = await self.pipeline.recheck(group, row["journal_id"])
            except AIConfigError as e:
                decision = Decision("pending_ai", str(e))
                self.on_event("problem", ("ai", e))
            if decision.reason == "pending_ai":
                pause = min(60 * 2 ** row["attempts"], 1800)
                self.state.postpone_retry(row["id"], now + pause)
            else:
                self.state.drop_retry(row["id"])
                self._report(group, decision)
                if decision.reason == "sent":
                    await self._deliver(group, decision.verdict.title, missed)
        self.state.commit()

    async def _deliver(self, group: Group, title: str, missed: bool) -> None:
        photos = []
        if any(m.has_media for m in group.messages):
            try:
                photos = await self.source.photos(
                    group.first.chat_id, group.msg_ids, self.config.max_photos)
            except Exception as e:  # the card matters more than its photos
                self.say(f"Фото не скачались: {type(e).__name__}")
        try:
            if not await self.outbox.deliver(group, title, photos, missed):
                self.say("Нет связи с ботом, карточка отправится позже.")
        except BotError as e:
            self.on_event("problem", ("bot", e))
            self.say(f"Бот не смог отправить карточку: {e}")

    def _report(self, group: Group, decision: Decision) -> None:
        if decision.reason in ("sent", "ai_not_seeking", "ai_not_match"):
            self.on_event("ok", "ai")
        self.on_event("decision", decision.reason)
        text = " ".join(group.text.split())[:50]
        clock = time.strftime("%H:%M", time.localtime(group.last_date))
        self.say(f"{clock} «{group.first.chat_title}» | "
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
