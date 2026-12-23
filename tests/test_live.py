import json
import asyncio
import datetime
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from telethon.errors import FloodWaitError
from telethon.tl import types

from helpers import msg
from parser_core import telegram
from parser_core.account import qr_text
from parser_core.ai import AIBadAnswer, AIConfigError, AIUnavailable
from parser_core.blocks import Answer
from parser_core.models import Attachment
from parser_core.config import BotConfig, Config, update_config
from parser_core.live import BotRun, Live
from parser_core.pipeline import Pipeline
from parser_core.state import State

NOW = 1_000_000
CHAT_ID = -1000000000010  # bare id 10
ORDER = "Нужен мастер положить плитку в ванной"


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


class FakeSource:
    def __init__(self, history=(), latest=100):
        self.history, self.latest = list(history), latest
        self.chat = SimpleNamespace(id=CHAT_ID, title="Чат", type="private_supergroup")
        self.asked_photos = []
        self.during_catch_up = []

    async def chats(self):
        return [self.chat, SimpleNamespace(id=-1000000000099, title="Не выбран",
                                           type="public_channel")]

    def listen(self, chats, callback, on_edit=None, on_delete=None):
        self.listened, self.push = chats, callback
        self.edit, self.delete = on_edit, on_delete

    async def latest_id(self, chat):
        return self.latest

    def closed(self):
        return False

    async def messages_after(self, chat, last_id, since):
        for message in self.during_catch_up:
            self.push(message)
        return [m for m in self.history if m.msg_id > last_id and m.date >= since]

    async def attachments(self, chat_id, msg_ids, photos=5, gifs=0, files=0):
        self.asked_photos.append((chat_id, msg_ids, photos, gifs, files))
        return [Attachment("photo", b"jpg")] if photos else []


class FakeAI:
    """Answers every block so that the message goes on; the title is «Плитка»."""

    prices = None

    async def close(self): ...

    def __init__(self, *failures):
        self.failures, self.texts = list(failures), []

    async def ask(self, block, prompt):
        if self.failures:
            raise self.failures.pop(0)
        self.texts.append(prompt)
        sample = {"bool": True, "number": 0.9, "text": "x", "other": "x"}
        data = {f.name: ("Плитка" if f.name == "заголовок" else
                         f.options[0] if f.kind == "choice" else sample[f.kind])
                for f in block.fields}
        return Answer(text="ок", data=data if block.use_fields else None)


class FakeOutbox:
    def __init__(self):
        self.cards, self.heads = [], []

    async def deliver(self, group, title, attachments=(), missed=False, extra=None,
                      journal_id=None, head=""):
        self.cards.append((group.msg_ids, [a.data for a in attachments], missed))
        self.extra = extra
        self.heads.append(head)
        return True


def run_for(bot, state, ai=None, outbox=None):
    return BotRun(bot, Pipeline(bot, state, ai or FakeAI(), retry_delays=()),
                  outbox or FakeOutbox())


def make(source=None, ai=None, state=None, **settings):
    bot = BotConfig(id="b1", name="Бот", chats=[CHAT_ID], **settings)
    state = state or State()
    clock, source = Clock(), source or FakeSource()
    one = run_for(bot, state, ai)
    live = Live(Config(bots=[bot]), state, source, [one], say=lambda text: None,
                chat_pause=0, clock=clock)
    return live, source, one.outbox, clock


def bot_of(live):
    return next(iter(live.bots.values())).config


def run(coroutine):
    return asyncio.run(coroutine)


def settle(live, clock, seconds=30):
    clock.now += seconds
    run(live.step())


def order(msg_id=101, text=ORDER, date=NOW, **extra):
    return msg(text, msg_id=msg_id, date=date, **extra)


def test_new_chat_starts_from_the_latest_message():
    live, source, outbox, clock = make(FakeSource(history=[order(50)]))
    run(live.start())
    settle(live, clock)
    assert live.state.last_id(10) == 100 and outbox.cards == []
    assert source.listened == [source.chat]  # only the chosen chat


def test_live_message_goes_out_at_once_and_its_continuation_is_glued():
    live, source, outbox, clock = make()
    run(live.start())
    first, second = order(101, "Нужен мастер", has_media=True), order(102, "положить плитку")
    source.push(first)
    source.push(first)  # delivered twice by Telegram
    run(live.step())
    assert outbox.cards == [([101], [b"jpg"], False)]  # no waiting for the author
    assert live.state.last_id(10) == 101
    source.push(second)
    settle(live, clock, 5)
    [row] = live.state.recent(5)  # still one message in the journal
    assert json.loads(row["msg_ids"]) == [101, 102] and row["text"] == "Нужен мастер\nположить плитку"
    assert [c["kind"] for c in live.state.changes()] == ["glue"]
    assert live.state.last_id(10) == 102
    source.push(second)
    settle(live, clock)
    assert len(live.state.changes()) == 1


def test_missed_messages_are_marked_and_old_ones_skipped():
    state = State()
    state.set_last_id(10, 100)
    history = [order(101, ORDER + " старый", date=NOW - 90_000, author="a"),
               order(102, date=NOW - 3600, author="b")]
    source = FakeSource(history)
    source.during_catch_up = [history[1], order(103, "Нужен электрик срочно", author="c")]
    live, _, outbox, clock = make(source, state=state)
    run(live.start())
    settle(live, clock)
    assert [(ids, missed) for ids, _, missed in outbox.cards] == [([102], True), ([103], False)]
    assert state.last_id(10) == 103


def test_catch_up_can_be_turned_off():
    state = State()
    state.set_last_id(10, 90)
    live, _, outbox, clock = make(FakeSource(history=[order(95)]), state=state, catch_up=False)
    run(live.start())
    settle(live, clock)
    assert outbox.cards == [] and state.last_id(10) == 100


def test_nothing_waits_so_the_progress_moves_at_once():
    live, source, _, clock = make()
    run(live.start())
    source.push(order(101, author="slow"))
    source.push(order(102, "Нужен электрик срочно", author="fast", date=NOW + 20))
    source.push(order(103, "ок", author=None, date=NOW + 20))
    run(live.step())
    assert live.state.last_id(10) == 103


@pytest.mark.parametrize("failure", [AIUnavailable("down"), AIConfigError("no money")])
def test_message_waits_for_the_ai_and_is_not_lost(failure):
    live, source, outbox, clock = make(ai=FakeAI(failure))
    run(live.start())
    source.push(order())
    settle(live, clock)
    assert outbox.cards == [] and live.state.recent(1)[0]["reason"] == "pending_ai"
    settle(live, clock, 61)
    assert [ids for ids, *_ in outbox.cards] == [[101]]
    assert live.state.due_retry(NOW * 2) is None


def test_broken_chat_does_not_stop_the_start():
    class Broken(FakeSource):
        async def latest_id(self, chat):
            raise RuntimeError("private now")

    live, source, outbox, clock = make(Broken())
    run(live.start())
    source.push(order())
    settle(live, clock)
    assert len(outbox.cards) == 1


def channel(broadcast=False, username=None):
    return types.Channel(id=10, title="Ремонт", photo=types.ChatPhotoEmpty(),
                         date=None, broadcast=broadcast, megagroup=not broadcast,
                         username=username)


def raw(media=None, **extra):
    data = {"id": 7, "message": ORDER, "media": media, "out": False, "grouped_id": None,
            "post_author": None,
            "date": datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)}
    return SimpleNamespace(**(data | extra))


def test_telegram_message_is_converted():
    chat = telegram.describe_chat(CHAT_ID, channel(username="cy_chat"))
    assert (chat.type, chat.username) == ("public_supergroup", "cy_chat")
    user = types.User(id=5, first_name="Иван", last_name="П", username="ivan", bot=False)
    message = telegram.to_message(raw(), chat, user)
    assert (message.chat_id, message.msg_id, message.text) == (10, 7, ORDER)
    assert (message.author_id, message.author_name, message.author_username) == \
        ("user5", "Иван П", "ivan")


def test_channel_post_belongs_to_the_channel():
    chat = telegram.describe_chat(CHAT_ID, channel(broadcast=True))
    message = telegram.to_message(raw(), chat, chat.entity)
    assert chat.type == "private_channel"
    assert (message.author_id, message.author_username) == ("channel10", "")
    assert telegram.describe_chat(5, types.User(id=5)) is None


def test_flood_wait_is_obeyed(monkeypatch):
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    async def request():
        if not slept:
            raise FloodWaitError(request=None, capture=7)
        return "ok"

    monkeypatch.setattr(telegram.asyncio, "sleep", sleep)
    assert run(telegram.patiently(request)) == "ok" and slept == [8]


def test_reading_only_the_new_part_of_history():
    when = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc)

    class Client:
        """Has only what reading needs: any other call would fail the test."""

        async def iter_messages(self, entity, min_id, limit):
            for number, age in ((105, 10), (104, 20), (103, 5000)):  # newest first
                item = raw(id=number, date=when(NOW - age))
                item.get_sender = self.nobody
                yield item

        async def nobody(self):
            return None

    chat = telegram.describe_chat(CHAT_ID, channel())
    found = run(telegram.TelegramSource(Client()).messages_after(chat, 100, NOW - 3600))
    assert [m.msg_id for m in found] == [104, 105]


def test_nothing_in_the_reader_can_send_or_mark_as_read():
    code = Path(telegram.__file__).read_text(encoding="utf-8")
    for forbidden in ("send_", "send(", "read_acknowledge", "mark_read", "JoinChannel",
                      "ImportChatInvite", "forward_messages", "delete_", "edit_"):
        assert forbidden not in code


def test_qr_code_is_drawn():
    assert qr_text("tg://login?token=abc").count("\n") > 10


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_config_with_api_hash_is_private(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{}")
    path.chmod(0o664)
    update_config(path, api_hash="a" * 32)
    assert path.stat().st_mode & 0o077 == 0


def test_message_interrupted_in_the_ai_is_not_its_own_duplicate():
    """The program is stopped while the AI thinks; the next start must still send the order."""
    state = State()
    state.set_last_id(10, 100)
    live, source, _, clock = make(FakeSource(), ai=FakeAI(asyncio.CancelledError()), state=state)
    run(live.start())
    source.push(order())
    with pytest.raises(asyncio.CancelledError):
        settle(live, clock)
    state.commit()  # the buttons or the exit save everything

    again, _, outbox, clock = make(FakeSource(history=[order()]), state=state)
    run(again.start())
    settle(again, clock)
    assert [ids for ids, *_ in outbox.cards] == [[101]]


def test_chats_change_without_a_restart():
    live, source, outbox, clock = make()
    run(live.start())
    source.push(order())
    settle(live, clock)
    bot_of(live).chats = []
    run(live.change_chats())
    assert source.listened == [] and live.state.last_id(10) is None
    bot_of(live).chats = [CHAT_ID]
    source.latest = 500
    run(live.change_chats())
    assert live.state.last_id(10) == 500  # starts afresh, no flood of old messages


def test_retried_message_stays_one_journal_row():
    live, source, _, clock = make(ai=FakeAI(AIUnavailable("down")))
    run(live.start())
    source.push(order())
    settle(live, clock)
    settle(live, clock, 61)
    assert [row["reason"] for row in live.state.recent(10)] == ["sent"]
    assert live.state.counts(0) == {"read": 1, "sent": 1, "dropped": 0}


def test_model_that_breaks_the_form_is_asked_rarely():
    bad = [AIBadAnswer("not JSON", "openai:gpt-6-luna") for _ in range(8)]
    ai = FakeAI(*bad)
    live, source, _, clock = make(ai=ai)
    told = []
    live.on_event = lambda kind, data=None: told.append((kind, data))
    run(live.start())
    source.push(order())
    settle(live, clock)
    assert len(ai.failures) == 6  # one message: asked twice at once
    settle(live, clock, 300)
    assert len(ai.failures) == 6  # an unreachable company would have been asked again by now
    settle(live, clock, 400)
    assert len(ai.failures) == 4
    assert ("problem", ("form", "openai:gpt-6-luna")) in told


def test_old_database_is_upgraded(tmp_path):
    import sqlite3
    path = tmp_path / "state.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE hashes (hash TEXT PRIMARY KEY, first_ts INTEGER NOT NULL)")
    db.execute("INSERT INTO hashes VALUES ('h', 100)")
    db.execute("CREATE TABLE blacklist (author_id TEXT PRIMARY KEY)")
    db.commit()
    db.close()
    state = State(path)
    assert state.is_duplicate("h", 150, 1000, "1/1")
    state.block("user1", "Имя")
    assert state.blocked()[0]["author_name"] == "Имя"


def two_bots(state=None, source=None, first=None, second=None):
    state, clock, source = state or State(), Clock(), source or FakeSource()
    a = BotConfig(**{"id": "a", "name": "Первый", "chats": [CHAT_ID], **(first or {})})
    b = BotConfig(**{"id": "b", "name": "Второй", "chats": [CHAT_ID], **(second or {})})
    runs = [run_for(a, state), run_for(b, state)]
    live = Live(Config(bots=[a, b]), state, source, runs, say=lambda text: None,
                chat_pause=0, clock=clock)
    return live, source, runs, clock


def test_one_message_goes_to_every_bot_of_its_chat():
    live, source, (a, b), clock = two_bots()
    run(live.start())
    source.push(order(has_media=True))
    settle(live, clock)
    assert a.outbox.cards == b.outbox.cards == [([101], [b"jpg"], False)]
    assert len(source.asked_photos) == 1  # downloaded once for both
    assert {row["bot_id"] for row in live.state.recent(10)} == {"a", "b"}
    assert live.state.counts(bot_id="a")["sent"] == 1


def test_bot_hears_only_its_own_chats():
    live, source, (a, b), clock = two_bots(second={"chats": [-1000000000099]})
    run(live.start())
    assert {c.id for c in source.listened} == {CHAT_ID, -1000000000099}
    source.push(order())
    settle(live, clock)
    assert len(a.outbox.cards) == 1 and b.outbox.cards == []


def test_missed_messages_follow_each_bots_setting():
    state = State()
    state.set_last_id(10, 100)
    live, source, (a, b), clock = two_bots(state, FakeSource(history=[order()]),
                                           second={"catch_up": False})
    run(live.start())
    settle(live, clock)
    assert len(a.outbox.cards) == 1 and b.outbox.cards == []


def test_duplicates_are_counted_per_bot():
    live, source, (a, b), clock = two_bots()
    run(live.start())
    post = ORDER + ", центр города, бюджет обсудим при встрече"
    source.push(order(101, post))
    settle(live, clock)
    source.push(order(102, post, author="user2"))  # the same post again
    settle(live, clock)
    assert len(a.outbox.cards) == len(b.outbox.cards) == 1


def test_waiting_message_of_a_switched_off_bot_is_kept():
    state = State()
    state.add_retry('{"missed": false, "group": "[]"}', 0, None, "gone")
    live, source, _, clock = make(state=state)
    run(live.start())
    settle(live, clock)
    row = state.db.execute("SELECT * FROM retries").fetchone()
    assert row["next_try"] > NOW


def test_card_switches_decide_what_is_downloaded():
    live, source, (a, b), clock = two_bots()
    b.config.card.photos = False
    b.config.card.files = True
    run(live.start())
    source.push(order(has_media=True))
    settle(live, clock)
    assert a.outbox.cards[0][1] == [b"jpg"] and b.outbox.cards[0][1] == []
    assert sorted(asked[2:] for asked in source.asked_photos) == [(0, 3, 3), (5, 3, 0)]
    assert a.outbox.extra["блок 2: заголовок"] == "Плитка"  # answers reach the card


def test_only_photos_animations_and_files_are_attached():
    from parser_core.telegram import _attachment_kind
    photo = SimpleNamespace(media=types.MessageMediaPhoto())
    plain = dict(gif=False, video=False, voice=False, audio=False, sticker=False,
                 video_note=False, document=None)
    doc = lambda **kw: SimpleNamespace(media=object(), **(plain | {"document": object()} | kw))
    assert _attachment_kind(photo) == "photo"
    assert _attachment_kind(doc(gif=True)) == "gif"
    assert _attachment_kind(doc()) == "file"
    assert _attachment_kind(doc(video=True)) == "" and _attachment_kind(doc(voice=True)) == ""
    assert _attachment_kind(SimpleNamespace(media=None)) == ""


def test_topic_of_a_message():
    from parser_core.telegram import GENERAL_TOPIC, topic_of
    in_topic = SimpleNamespace(reply_to=types.MessageReplyHeader(
        forum_topic=True, reply_to_msg_id=55, reply_to_top_id=7))
    first = SimpleNamespace(reply_to=types.MessageReplyHeader(forum_topic=True,
                                                              reply_to_msg_id=7))
    assert topic_of(in_topic) == 7 and topic_of(first) == 7
    assert topic_of(SimpleNamespace(reply_to=None)) == GENERAL_TOPIC
