"""Listens to the chats of all bots, catches up after a break, and feeds each bot's funnel."""
import asyncio
import collections
import dataclasses
import json
import time
from dataclasses import dataclass

from .ai import AIConfigError
from .bot import BotError
from .cards import DELETED_HEAD, EDITED_HEAD, FOUND_AFTER_EDIT, GLUED_HEAD, NOT_ORDER_HEAD
from .config import BotConfig, Config
from .delivery import Outbox
from .models import Group, Message
from .pipeline import REASONS, Decision, Pipeline
from .splicer import Splicer
from .state import State, text_hash

SLEEP_GAP = 120  # a one-second pause that took this long means the computer slept
LOGIN_LOST = "Вход слетел. Выполните: python -m parser_core login"
# Telegram tells about edits and deletions as they happen. In case it did not (the program
# was off, an ordinary group, a lost update), each message that matters is also looked at
# again this many seconds after it came.
CHECK_STEPS = (30, 60, 120, 180, 240, 300, 600, 1200, 3600)
CHECK_PAUSE = 15  # seconds between rounds of checks: the messages of a chat go in one request
# what an edit can change: orders, messages a block stopped, and those that were too short
WATCHED = {"sent", "ai_dropped", "pending_ai", "too_short", "no_text", "no_keywords"}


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
        state.keep_payload = True  # gluing and edits rebuild the message from the journal
        self.source = source
        self.bots = {run.config.id: run for run in bots}
        self.say = say
        self.chat_pause = chat_pause
        self.clock = clock
        self.on_event = on_event  # "online", "offline", "message", "decision", "problem", "ok"
        self.stopping = False
        # ("new", Group), ("edit", (chat id, message id, text, Message or None)),
        # ("delete", (chat id or None, message ids))
        self.queue: collections.deque[tuple] = collections.deque()
        self._next_checks = 0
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
            raise NoChats("Не выбраны чаты. Выберите их в окне программы: python -m app")
        if len(self.chats) < len(wanted):
            self.say(f"Часть чатов не найдена: {len(wanted) - len(self.chats)} "
                     "(аккаунт из них вышел?)")
        self._buffer = []  # keep live messages until older ones are in
        self._listen()
        await self.catch_up()

    def _watching(self) -> bool:
        return any(run.config.watch_changes for run in self.bots.values())

    def watch_changed(self) -> None:
        """A scheme started or stopped following edits: apply it without reconnecting."""
        if self.chats:
            self._listen()

    def _listen(self) -> None:
        if self._watching():
            self.source.listen(self.chats, self.on_live, on_edit=self.on_edit,
                               on_delete=self.on_delete)
        else:
            self.source.listen(self.chats, self.on_live)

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
        self._listen()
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

    def on_edit(self, message: Message) -> None:
        self.queue.append(("edit", (message.chat_id, message.msg_id, message.text, message)))

    def on_delete(self, chat_id: int | None, msg_ids: list[int]) -> None:
        self.queue.append(("delete", (chat_id, list(msg_ids))))

    def _take(self, message: Message, missed: bool) -> bool:
        key = (message.chat_id, message.msg_id)
        if key in self._inflight or self.state.is_seen(*key):
            return False
        self._inflight.add(key)
        if missed:
            self._missed.add(key)
        return True

    def receive(self, message: Message, missed: bool = False) -> None:
        """A live message goes to the AI at once: no waiting for the author to finish.

        If the author writes more, the new message is glued to the old one and only
        what may change is asked again (see _glue).
        """
        if self._take(message, missed):
            self.queue.append(("new", Group([message])))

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
        runs = [run for run in self.bots.values() if run.listens(bare) and run.config.catch_up]
        hours = [run.config.catch_up_hours for run in runs]
        if last is None or not hours:  # a new chat: history is not touched
            self.state.set_last_id(bare, await self.source.latest_id(chat))
            self.state.commit()
            return
        since = self.clock() - max(hours) * 3600
        missed = await self.source.messages_after(chat, last, since)
        # what came while the computer was off is all here: glue it before asking the AI
        # (as widely as any scheme wants; each one then cuts it its own way, see _parts)
        window = max(run.config.splice_max_seconds for run in runs)
        splicer, groups = Splicer(window, window), []
        for message in missed:
            if self._take(message, True):
                groups += splicer.add(message)
        groups += splicer.flush_all()
        self.queue.extend(("new", g) for g in sorted(groups, key=lambda g: g.first.msg_id))
        if missed:
            self.say(f"«{chat.title}»: пропущенных сообщений {len(missed)}")

    async def step(self) -> None:
        """One turn of the main loop: new messages, edits and deletions, one retry, checks."""
        while self.queue and not self.stopping:
            kind, data = self.queue.popleft()
            if kind == "new":
                await self._handle(data)
            elif kind == "edit":
                await self._edited(*data)
            else:
                await self._deleted(*data)
        if not self.stopping:
            await self._retry_one()
        if not self.stopping and self._watching():
            await self._check_some()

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
                self.state.purge_tracked(int(hour) - 2 * 86400)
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
            if not run.listens(group.first.chat_id, group.first.topic_id):
                continue
            for part in self._parts(run, group):
                if not missed or self._wants_missed(run, part):
                    await self._decide(run, part, missed, downloads)
        self._finish(keys)

    @staticmethod
    def _parts(run: BotRun, group: Group) -> list[Group]:
        """Missed messages glued by this scheme's own time and number of messages."""
        if len(group.messages) == 1:
            return [group]
        window = run.config.splice_max_seconds
        splicer, parts = Splicer(window, window, run.config.splice_max_messages), []
        for message in group.messages:
            parts += splicer.add(message)
        return parts + splicer.flush_all()

    async def _decide(self, run: BotRun, group: Group, missed: bool, downloads: dict) -> None:
        """One scheme's decision on a new message, or on what continues an earlier one."""
        if row := self._glue_target(run, group):
            await self._glue(run, row, group, missed)
            return
        try:
            decision = await run.pipeline.process(group)
        except AIConfigError as e:
            decision = Decision("pending_ai", str(e))
            decision.journal_id = self.state.log(group, decision.reason, decision.detail,
                                                 bot_id=run.config.id)
            self.on_event("problem", ("ai", e))
            self.say(f"Проверьте ключ нейросети и баланс: {e}")
        if decision.reason == "pending_ai":
            self._tell_bad(decision)
            self.state.add_retry(_pack(group, missed), int(self.clock()) + _pause(decision, 0),
                                 decision.journal_id, run.config.id)
        self._report(run, group, decision)
        self._watch(run, group, decision.reason)
        if decision.reason == "sent":
            files = await self._attachments(run, group, downloads)
            await self._deliver(run, group, decision, missed, files)
        self.state.commit()

    # --- continuations, edits and deletions ---

    def _glue_target(self, run: BotRun, group: Group):
        """The author's previous message this one continues, as the old 25-second wait did."""
        m = group.first
        if m.author_id is None or m.is_service or m.author_is_bot or m.outgoing:
            return None
        window = run.config.splice_max_seconds
        row = self.state.last_entry_of(run.config.id, m.chat_id, m.author_id, m.date - window)
        if row is None or row["corrected"] or row["reason"] == "service":
            return None
        if not run.config.recheck_changes and row["reason"] not in ("sent", "pending_ai"):
            return None  # checked and dropped for good; this one gets its own check
        old = Group.unpack(row["payload"])
        if old.first.topic_id != m.topic_id or max(old.msg_ids) >= m.msg_id:
            return None
        return row

    async def _glue(self, run: BotRun, row, group: Group, missed: bool) -> None:
        """Adds what fits to the earlier message; the rest is only «…» on its card."""
        whole = Group.unpack(row["payload"])
        had_more, known = whole.more, set(whole.msg_ids)
        added = [whole.add(m, run.config.splice_max_messages) for m in group.messages
                 if m.msg_id not in known]
        whole.more = whole.more or group.more
        if any(added) or (row["reason"] == "pending_ai" and whole.more != had_more):
            await self._redo(run, row, whole, "glue", missed)
        elif whole.more != had_more:
            card = self.state.card_of(row["id"], run.config.id)
            await self._refresh_free(run, row, whole, "glue", card)

    async def _redo(self, run: BotRun, row, group: Group, kind: str,
                    missed: bool = False) -> None:
        """Decides again on a message that changed; the card follows the new decision."""
        now = int(self.clock())
        if row["reason"] == "pending_ai":  # it waits for the AI anyway: wait with the new text
            if retry := self.state.retry_of(row["id"]):
                self.state.update_retry(retry["id"], _pack(group, missed))
            self.state.rewrite(row["id"], group, "pending_ai", row["detail"], row["verdict"])
            self.state.track(run.config.id, group, row["id"])
            self._watch(run, group, "pending_ai")
            self.state.commit()
            return
        card = self.state.card_of(row["id"], run.config.id)
        if not run.config.recheck_changes:
            if row["reason"] == "sent":  # an order stays one, its card gets the new text
                await self._refresh_free(run, row, group, kind, card)
            return
        try:
            decision = await run.pipeline.redo(group, row, kind)
        except AIConfigError as e:
            decision = Decision("pending_ai", str(e))
            decision.journal_id = row["id"]
            self.on_event("problem", ("ai", e))
        if decision.reason == "pending_ai":
            self._tell_bad(decision)
            self.state.rewrite(row["id"], group, "pending_ai", decision.detail, row["verdict"])
            if not self.state.retry_of(row["id"]):
                self.state.add_retry(_pack(group, missed), now + _pause(decision, 0), row["id"],
                                     run.config.id)
            self._report(run, group, decision)
            self.state.commit()
            return
        self._report(run, group, decision)
        self._watch(run, group, decision.reason)
        head = GLUED_HEAD if kind == "glue" else EDITED_HEAD
        try:
            if decision.reason == "sent" and card:
                await run.outbox.refresh(card["id"], group, decision.detail, decision.values,
                                         head)
            elif decision.reason == "sent":
                files = await self._attachments(run, group, {})
                await run.outbox.deliver(group, decision.detail, files, missed,
                                         extra=decision.values, journal_id=row["id"],
                                         head=FOUND_AFTER_EDIT)
            elif card and not card["deleted"]:  # also when it was not an order before
                await run.outbox.refresh(card["id"], group, card["title"], None, NOT_ORDER_HEAD)
        except BotError as e:
            self.on_event("problem", ("bot", (run.config.id, e)))
            self.say(f"Бот не смог обновить карточку: {e}")
        self.state.commit()

    async def _refresh_free(self, run: BotRun, row, group: Group, kind: str, card) -> None:
        """The AI is not asked: the card follows the message, the answers stay as they were."""
        values = run.pipeline.keep(group, row, kind)
        self._watch(run, group, row["reason"])
        head = GLUED_HEAD if kind == "glue" else EDITED_HEAD
        if row["reason"] != "sent":
            head = NOT_ORDER_HEAD
        if card and not card["deleted"]:
            try:
                await run.outbox.refresh(card["id"], group, card["title"], values, head)
            except BotError as e:
                self.on_event("problem", ("bot", (run.config.id, e)))
                self.say(f"Бот не смог обновить карточку: {e}")
        self.state.commit()

    def _rows_of(self, chat_id: int | None, msg_id: int) -> list:
        rows = self.state.tracked(chat_id, msg_id)
        if chat_id is None:  # only ordinary groups come without a chat
            plain = {_bare(c.id) for c in self.chats if str(getattr(c, "type", "")).endswith(
                "_group")}
            rows = [r for r in rows if r["chat_id"] in plain]
        return rows

    async def _edited(self, chat_id: int, msg_id: int, text: str,
                      message: Message | None = None) -> None:
        self.state.set_check_text(chat_id, msg_id, text_hash(text))
        for tracked in self._rows_of(chat_id, msg_id):
            run = self.bots.get(tracked["bot_id"])
            row = self.state.entry(tracked["journal_id"])
            if run is None or not run.config.watch_changes or not _alive(row):
                continue
            old = Group.unpack(row["payload"])
            messages = [(message or dataclasses.replace(m, text=text)) if m.msg_id == msg_id
                        else m for m in old.messages]
            group = Group(messages, old.more)
            if text_hash(group.text) == row["text_hash"]:
                continue  # a picture or the look changed, not the words
            await self._redo(run, row, group, "edit")
        self.state.commit()

    async def _deleted(self, chat_id: int | None, msg_ids: list[int]) -> None:
        gone: dict[tuple, set[int]] = {}
        for msg_id in msg_ids:
            for tracked in self._rows_of(chat_id, msg_id):
                key = (tracked["bot_id"], tracked["journal_id"])
                gone.setdefault(key, set()).add(msg_id)
                self.state.drop_check(tracked["chat_id"], msg_id)
        for (bot_id, journal_id), ids in gone.items():
            run, row = self.bots.get(bot_id), self.state.entry(journal_id)
            if run is None or not run.config.watch_changes or not _alive(row):
                continue
            old = Group.unpack(row["payload"])
            rest = [m for m in old.messages if m.msg_id not in ids]
            if rest:  # one part of a glued message is gone: the rest is an edited message
                await self._redo(run, row, Group(rest, old.more), "edit")
                continue
            self.state.mark_deleted(journal_id)
            self.state.add_change(int(self.clock()), bot_id, journal_id, "delete",
                                  row["reason"], row["reason"])
            if retry := self.state.retry_of(journal_id):
                self.state.drop_retry(retry["id"])
            card = self.state.card_of(journal_id, bot_id)
            if card:
                try:
                    await run.outbox.show_deleted(card["id"], DELETED_HEAD)
                except BotError as e:
                    self.say(f"Бот не смог пометить карточку: {e}")
            self.say(f"«{old.first.chat_title}»: автор удалил сообщение")
        self.state.commit()

    def _watch(self, run: BotRun, group: Group, reason: str) -> None:
        if not run.config.watch_changes or reason not in WATCHED:
            return
        when = int(self.clock()) + CHECK_STEPS[0]
        for m in group.messages:
            self.state.watch(m.chat_id, m.msg_id, text_hash(m.text), when)

    async def _check_some(self) -> None:
        """Looks again at the watched messages whose time has come, one request per chat."""
        now = int(self.clock())
        if now < self._next_checks or not hasattr(self.source, "texts"):
            return
        self._next_checks = now + CHECK_PAUSE
        by_chat: dict[int, list] = {}
        for row in self.state.due_checks(now):
            by_chat.setdefault(row["chat_id"], []).append(row)
        for chat_id, rows in by_chat.items():
            try:
                texts = await self.source.texts(chat_id, [r["msg_id"] for r in rows])
            except Exception as e:  # Telegram asks to wait, no connection…: later
                self.say(f"Проверка правок отложена: {type(e).__name__}")
                for r in rows:
                    self.state.schedule_check(chat_id, r["msg_id"], r["text_hash"], r["step"],
                                              now + 300)
                continue
            for r in rows:
                if r["msg_id"] not in texts:  # the chat is not read any more
                    self.state.drop_check(chat_id, r["msg_id"])
                    continue
                text = texts[r["msg_id"]]
                if text is None:
                    self.queue.append(("delete", (chat_id, [r["msg_id"]])))
                    self.state.drop_check(chat_id, r["msg_id"])
                    continue
                if text_hash(text) != r["text_hash"]:
                    self.queue.append(("edit", (chat_id, r["msg_id"], text, None)))
                step = r["step"] + 1
                if step >= len(CHECK_STEPS):
                    self.state.drop_check(chat_id, r["msg_id"])
                else:
                    self.state.schedule_check(chat_id, r["msg_id"], text_hash(text), step,
                                              now + CHECK_STEPS[step] - CHECK_STEPS[step - 1])
        self.state.commit()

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
                self._tell_bad(decision)
                self.state.postpone_retry(row["id"], now + _pause(decision, row["attempts"]))
            else:
                self.state.drop_retry(row["id"])
                self._report(run, group, decision)
                self._watch(run, group, decision.reason)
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
        key = (tuple(group.msg_ids), wanted)
        if key not in downloads:
            try:
                downloads[key] = await self.source.attachments(
                    group.first.chat_id, group.msg_ids, *wanted)
            except Exception as e:  # the card matters more than its pictures
                self.say(f"Вложения не скачались: {type(e).__name__}")
                downloads[key] = []
        return downloads[key]

    async def _deliver(self, run: BotRun, group: Group, decision: Decision, missed: bool,
                       files: list) -> None:
        try:
            if not await run.outbox.deliver(group, decision.detail, files, missed,
                                            extra=decision.values,
                                            journal_id=decision.journal_id):
                self.say("Нет связи с ботом, карточка отправится позже.")
        except BotError as e:
            self.on_event("problem", ("bot", (run.config.id, e)))
            self.say(f"Бот не смог отправить карточку: {e}")

    def _tell_bad(self, decision: Decision) -> None:
        if decision.bad_model:
            self.on_event("problem", ("form", decision.bad_model))

    def _report(self, run: BotRun, group: Group, decision: Decision) -> None:
        if decision.reason in ("sent", "ai_dropped"):
            self.on_event("ok", "ai")
        self.on_event("decision", (run.config.id, decision.reason))
        text = " ".join(group.text.split())[:50]
        clock = time.strftime("%H:%M", time.localtime(group.last_date))
        self.say(f"{clock} «{group.first.chat_title}» → {run.config.name} | "
                 f"{REASONS.get(decision.reason, decision.reason)}: {text}")


def _pause(decision: Decision, attempts: int) -> int:
    """Seconds before the next try. An answer in a wrong form was paid: it is not asked often."""
    if decision.bad_model:
        return min(600 * 6 ** min(attempts, 5), 6 * 3600)
    return min(60 * 2 ** min(attempts, 10), 1800)


def _alive(row) -> bool:
    """A journal entry that can still follow its message."""
    return row is not None and not row["deleted"] and bool(row["payload"])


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
