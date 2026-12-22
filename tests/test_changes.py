"""Edits, deletions and continuations of messages: the card follows the message."""
import asyncio
import json

import pytest

from parser_core.blocks import Answer
from parser_core.cards import (DELETED_HEAD, EDITED_HEAD, FOUND_AFTER_EDIT, GLUED_HEAD,
                               NOT_ORDER_HEAD)
from parser_core.config import BotConfig, Config
from parser_core.delivery import Outbox
from parser_core.live import CHECK_STEPS, BotRun, Live
from parser_core.pipeline import Pipeline
from parser_core.state import State
from test_bot import CHAT, FakeTelegram
from test_live import CHAT_ID, NOW, Clock, FakeSource, order


class PickyAI:
    """The first block passes a message about tiles or a plumber; the last one only tiles."""

    def __init__(self):
        self.asked = []  # block numbers in the order asked

    async def ask(self, block, prompt):
        number = 1 if block.model.endswith("haiku-5-5") else 2
        self.asked.append(number)
        words = ("плитк", "сантехник") if number == 1 else ("плитк",)
        yes = any(word in prompt.lower() for word in words)
        data = {}
        for f in block.fields:
            data[f.name] = {"bool": yes, "number": 0.9, "choice": f.options[0] if f.options
                            else "", "text": "Плитка" if f.name == "заголовок" else ""}[f.kind]
        return Answer(text="ок", data=data)


class TextsSource(FakeSource):
    """Also answers the checks: msg_id -> current text, None for a deleted one."""

    def __init__(self):
        super().__init__()
        self.now_texts, self.asked = {}, []

    async def texts(self, chat_id, msg_ids):
        self.asked.append(list(msg_ids))
        return {i: self.now_texts.get(i, "") for i in msg_ids}


def make(recheck=True):
    state, clock, source, fake, ai = State(), Clock(), TextsSource(), FakeTelegram(), PickyAI()
    bot = BotConfig(id="b1", name="Бот", chats=[CHAT_ID], bot_chat_id=CHAT,
                    recheck_changes=recheck)
    outbox = Outbox(fake.bot, state, CHAT, bot_id="b1", config=bot)
    one = BotRun(bot, Pipeline(bot, state, ai, retry_delays=(), clock=clock), outbox)
    live = Live(Config(bots=[bot]), state, source, [one], say=lambda text: None,
                chat_pause=0, clock=clock)
    asyncio.run(live.start())
    return live, source, fake, ai, clock


def step(live, clock, seconds=1):
    clock.now += seconds
    asyncio.run(live.step())


def edit(source, message, text):
    source.edit(order(message.msg_id, text, date=message.date, author=message.author_id))


def test_order_card_is_edited_when_the_author_edits_the_message():
    live, source, fake, ai, clock = make()
    first = order(101, "Нужна плитка в ванной")
    source.push(first)
    step(live, clock)
    [card] = fake.sent()
    edit(source, first, "Нужна плитка в ванной и на кухне")
    step(live, clock)
    assert ai.asked == [1, 2, 2]  # only the last block is asked again
    [changed] = [p for m, p in fake.calls if m == "editMessageText"]
    assert [changed["message_id"]] == json.loads(live.state.card(1)["tg_ids"])
    assert EDITED_HEAD in changed["text"] and "на кухне" in changed["text"]
    assert changed["reply_markup"] == card["reply_markup"]  # the buttons stay
    row = live.state.recent(1)[0]
    assert row["edits"] == 1 and "на кухне" in row["text"]
    edit(source, first, "Нужна   плитка в ванной и на кухне")  # only spaces changed
    step(live, clock)
    assert ai.asked == [1, 2, 2]


def test_dropped_message_becomes_an_order_after_an_edit():
    live, source, fake, ai, clock = make()
    first = order(101, "Ищу сантехника, течёт кран")  # the first block passes, the last stops
    source.push(first)
    step(live, clock)
    assert fake.sent() == [] and ai.asked == [1, 2]
    edit(source, first, "Ищу сантехника, течёт кран, и ещё положить плитку")
    step(live, clock)
    assert ai.asked == [1, 2, 2]  # the first block's answer is kept
    [card] = fake.sent()
    assert FOUND_AFTER_EDIT in card["text"]
    [change] = live.state.changes()
    assert (change["kind"], change["before"], change["after"], change["from_block"]) == (
        "edit", "ai_dropped", "sent", 2)


def test_first_block_is_asked_again_when_it_stopped_the_message():
    live, source, fake, ai, clock = make()
    first = order(101, "Нужен мастер на кухню")
    source.push(first)
    step(live, clock)
    assert ai.asked == [1]
    edit(source, first, "Нужен мастер: плитка на кухне")
    step(live, clock)
    assert ai.asked == [1, 1, 2] and len(fake.sent()) == 1


def test_order_that_is_no_longer_one_is_marked():
    live, source, fake, ai, clock = make()
    first = order(101, "Нужна плитка в ванной")
    source.push(first)
    step(live, clock)
    edit(source, first, "Нужен сантехник в ванной")
    step(live, clock)
    [changed] = [p for m, p in fake.calls if m == "editMessageText"]
    assert NOT_ORDER_HEAD in changed["text"]


def test_continuation_reaches_a_card_that_is_no_longer_an_order():
    live, source, fake, ai, clock = make()
    first = order(101, "Нужна плитка в ванной")
    source.push(first)
    step(live, clock)
    edit(source, first, "Нужен сантехник в ванной")
    step(live, clock)
    source.push(order(102, "Район Лимассол", date=NOW + 40))
    step(live, clock)
    assert live.state.recent(1)[0]["reason"] == "ai_dropped"  # still not an order
    changed = [p for m, p in fake.calls if m == "editMessageText"][-1]
    assert NOT_ORDER_HEAD in changed["text"] and "Район Лимассол" in changed["text"]
    assert len(fake.sent()) == 1
    source.push(order(103, "И ещё плитка на кухне", date=NOW + 60))
    step(live, clock)
    changed = [p for m, p in fake.calls if m == "editMessageText"][-1]
    assert GLUED_HEAD in changed["text"] and "плитка на кухне" in changed["text"]
    assert len(fake.sent()) == 1  # the same card, an order again


def test_deleted_message_marks_its_card_red():
    live, source, fake, ai, clock = make()
    source.push(order(101, "Нужна плитка в ванной"))
    step(live, clock)
    source.delete(10, [101])
    step(live, clock)
    [changed] = [p for m, p in fake.calls if m == "editMessageText"]
    assert changed["text"].startswith(f"<b>{DELETED_HEAD}</b>") and "плитка" in changed["text"]
    row = live.state.recent(1)[0]
    assert row["deleted"] == 1 and live.state.card(1)["deleted"] == 1
    assert [c["kind"] for c in live.state.changes()] == ["delete"]
    edit(source, order(101), "Нужна плитка и обои")  # nothing more happens to a deleted one
    step(live, clock)
    assert len([m for m, _ in fake.calls if m == "editMessageText"]) == 1


def test_deletion_in_an_ordinary_group_comes_without_the_chat():
    live, source, fake, ai, clock = make()
    source.chat.type = "private_group"
    source.push(order(101, "Нужна плитка в ванной"))
    step(live, clock)
    source.delete(None, [101])
    step(live, clock)
    assert live.state.recent(1)[0]["deleted"] == 1


def test_continuation_updates_the_card_instead_of_sending_another():
    live, source, fake, ai, clock = make()
    source.push(order(101, "Нужна плитка в ванной"))
    step(live, clock)
    source.push(order(102, "Район Лимассол", date=NOW + 40))
    step(live, clock)
    assert len(fake.sent()) == 1 and ai.asked == [1, 2, 2]
    [changed] = [p for m, p in fake.calls if m == "editMessageText"]
    assert "Район Лимассол" in changed["text"]
    source.push(order(103, "Нужна плитка в ванной", author="other", date=NOW + 50))
    step(live, clock)
    assert len(fake.sent()) == 2  # another author is another message


def test_rechecks_are_off_by_default():
    assert BotConfig().recheck_changes is False


def test_without_rechecks_an_order_card_follows_the_message_for_free():
    live, source, fake, ai, clock = make(recheck=False)
    first = order(101, "Нужна плитка в ванной")
    source.push(first)
    step(live, clock)
    [card] = fake.sent()
    source.push(order(102, "Район Лимассол", date=NOW + 40))
    step(live, clock)
    edit(source, first, "Нужен сантехник в ванной")  # the AI would say no, but is not asked
    step(live, clock)
    assert ai.asked == [1, 2] and len(live.state.calls()) == 0
    glued, edited = [p for m, p in fake.calls if m == "editMessageText"]
    assert GLUED_HEAD in glued["text"] and "Район Лимассол" in glued["text"]
    assert EDITED_HEAD in edited["text"] and "сантехник" in edited["text"]
    assert "Район Лимассол" in edited["text"] and "<b>Плитка</b>" in edited["text"]
    assert edited["reply_markup"] == card["reply_markup"]
    assert len(fake.sent()) == 1
    row = live.state.recent(1)[0]
    assert row["reason"] == "sent" and row["edits"] == 2
    source.delete(10, [101, 102])  # deletions cost nothing and still work
    step(live, clock)
    assert live.state.recent(1)[0]["deleted"] == 1


def test_without_rechecks_an_edit_of_a_dropped_message_changes_nothing():
    live, source, fake, ai, clock = make(recheck=False)
    first = order(101, "Ищу сантехника, течёт кран")
    source.push(first)
    step(live, clock)
    edit(source, first, "Ищу сантехника, и ещё положить плитку")
    step(live, clock)
    assert ai.asked == [1, 2] and fake.sent() == []


def test_without_rechecks_the_next_message_after_a_dropped_one_is_checked_once():
    """«Здравствуйте», then the order itself: the order must not be lost."""
    live, source, fake, ai, clock = make(recheck=False)
    source.push(order(101, "Всем здравствуйте, соседи"))
    step(live, clock)
    source.push(order(102, "Нужна плитка в ванной", date=NOW + 20))
    step(live, clock)
    assert ai.asked == [1, 1, 2] and len(fake.sent()) == 1
    assert len(live.state.recent(5)) == 2


def test_continuation_after_the_window_is_a_new_message():
    live, source, fake, ai, clock = make()
    source.push(order(101, "Нужна плитка в ванной"))
    step(live, clock)
    late = NOW + live.bots["b1"].config.splice_max_seconds + 1
    source.push(order(102, "Нужна плитка на кухне", date=late))
    step(live, clock)
    assert len(fake.sent()) == 2 and live.state.changes() == []


def test_missed_edits_and_deletions_are_found_by_the_checks():
    live, source, fake, ai, clock = make()
    source.push(order(101, "Ищу сантехника, течёт кран"))
    source.push(order(102, "Нужна плитка в ванной", author="other"))
    step(live, clock)
    source.now_texts = {101: "Ищу сантехника и плиточника, плитка отвалилась",
                        102: None}
    step(live, clock, CHECK_STEPS[0])
    assert source.asked == [[101, 102]]  # one request for the chat
    step(live, clock)
    texts = [p["text"] for p in fake.sent()]
    assert any(FOUND_AFTER_EDIT in t for t in texts)
    assert live.state.entry(2)["deleted"] == 1
    # the deleted one is not looked at again, the other one goes on to the next step
    step(live, clock, CHECK_STEPS[1] - CHECK_STEPS[0])
    assert source.asked[-1] == [101]


def test_checks_stop_after_the_last_step():
    live, source, fake, ai, clock = make()
    source.push(order(101, "Ищу сантехника, течёт кран"))
    step(live, clock)
    source.now_texts = {101: "Ищу сантехника, течёт кран"}
    for _ in CHECK_STEPS:
        step(live, clock, 3600)
    count = len(source.asked)
    assert count == len(CHECK_STEPS)
    step(live, clock, 3600)
    assert len(source.asked) == count


def test_unimportant_messages_are_not_checked():
    live, source, fake, ai, clock = make()
    source.push(order(101, "Вошёл в группу", is_service=True))
    source.push(order(102, "Продам диван", author="seller"))  # the first block stops it
    step(live, clock)
    step(live, clock, CHECK_STEPS[0])
    assert source.asked == [[102]]


def test_card_of_a_continued_message_waits_for_a_lost_connection():
    live, source, fake, ai, clock = make()
    fake.fail["sendMessage"] = 502
    source.push(order(101, "Нужна плитка в ванной"))
    step(live, clock)
    assert fake.sent() and live.state.unsent_cards("b1") == [1]
    source.push(order(102, "и на кухне", date=NOW + 10))
    step(live, clock)
    parts = json.loads(live.state.card(1)["parts"])
    assert "и на кухне" in parts[0]  # it goes out in the new form later


def test_message_waiting_for_the_ai_waits_with_its_new_text():
    from parser_core.ai import AIUnavailable

    live, source, fake, ai, clock = make()
    real = ai.ask
    down = {"on": True}

    async def ask(block, prompt):
        if down["on"]:
            raise AIUnavailable("down")
        return await real(block, prompt)

    ai.ask = ask
    first = order(101, "Нужна плитка в ванной")
    source.push(first)
    step(live, clock)
    edit(source, first, "Нужна плитка в ванной, срочно")
    step(live, clock)
    down["on"] = False
    step(live, clock, 61)
    [card] = fake.sent()
    assert "срочно" in card["text"]
    assert len(live.state.recent(5)) == 1


def test_long_card_that_grows_is_sent_again():
    live, source, fake, ai, clock = make()
    source.push(order(101, "Нужна плитка в ванной"))
    step(live, clock)
    source.push(order(102, "подробности " * 400, date=NOW + 10))  # now two messages long
    step(live, clock)
    edits = [p for m, p in fake.calls if m == "editMessageText"]
    assert len(edits) == 1 and edits[0]["text"].startswith("<b>🔁")
    assert len(fake.sent()) == 3  # the old one, and the new card in two parts


def chatter(source, live, clock, count, start=1, **more):
    """The order and then «часть 2», «часть 3»… up to `count` messages, 10 seconds apart."""
    for n in range(start, count + 1):
        source.push(order(100 + n, "Нужна плитка в ванной" if n == 1 else f"часть {n}",
                          date=NOW + n * 10, **more))
        step(live, clock)


def edits_of(fake):
    return [p["text"] for m, p in fake.calls if m == "editMessageText"]


@pytest.mark.parametrize("recheck", [False, True])
def test_a_card_takes_five_messages_and_then_dots(recheck):
    live, source, fake, ai, clock = make(recheck)
    chatter(source, live, clock, 5)
    assert "часть 5" in edits_of(fake)[-1] and "…" not in edits_of(fake)[-1]
    asked = len(ai.asked)
    assert asked == (6 if recheck else 2)
    chatter(source, live, clock, 6, start=6)
    last = edits_of(fake)[-1]
    assert "часть 5\n…" in last and "часть 6" not in last
    count = len(edits_of(fake))
    assert count == 5
    chatter(source, live, clock, 8, start=7)
    assert len(edits_of(fake)) == count and len(fake.sent()) == 1  # nothing more happens
    assert len(ai.asked) == asked and len(live.state.recent(9)) == 1
    assert live.state.is_seen(10, 108) and live.state.last_id(10) == 108


def test_extra_messages_do_not_touch_the_card_and_the_dots_stay():
    live, source, fake, ai, clock = make(recheck=False)
    chatter(source, live, clock, 7)
    count = len(edits_of(fake))
    edit(source, order(106, "часть 6", date=NOW + 60), "совсем другое")
    source.delete(10, [107])
    step(live, clock)
    assert len(edits_of(fake)) == count
    edit(source, order(102, "часть 2", date=NOW + 20), "часть 2 исправлена")
    step(live, clock)
    last = edits_of(fake)[-1]
    assert "часть 2 исправлена" in last and "часть 5\n…" in last
    source.delete(10, [103])  # a free place is not taken by what comes later
    step(live, clock)
    chatter(source, live, clock, 8, start=8)
    assert "часть 8" not in edits_of(fake)[-1] and "часть 5\n…" in edits_of(fake)[-1]
    assert ai.asked == [1, 2]


def test_after_the_window_the_author_starts_a_new_message():
    live, source, fake, ai, clock = make(recheck=False)
    chatter(source, live, clock, 6)
    source.push(order(120, "Нужна плитка на кухне", date=NOW + 10 + 301))
    step(live, clock)
    assert len(fake.sent()) == 2 and "…" not in fake.sent()[-1]["text"]


def test_dots_survive_a_restart():
    live, source, fake, ai, clock = make(recheck=False)
    chatter(source, live, clock, 6)
    count = len(edits_of(fake))
    again = Live(live.config, live.state, source, list(live.bots.values()),
                 say=lambda text: None, chat_pause=0, clock=clock)
    asyncio.run(again.start())
    chatter(source, again, clock, 7, start=7)
    assert len(edits_of(fake)) == count and len(fake.sent()) == 1


def test_missed_messages_have_the_same_limit():
    live, source, fake, ai, clock = make(recheck=False)
    source.history = [order(100 + n, "Нужна плитка в ванной" if n == 1 else f"часть {n}",
                            date=NOW - 100 + n) for n in range(1, 9)]
    asyncio.run(live.catch_up())
    step(live, clock)
    [card] = fake.sent()
    assert "часть 5\n…" in card["text"] and "часть 6" not in card["text"]
    assert ai.asked == [1, 2] and live.state.last_id(10) == 108


def test_an_album_counts_as_one_message():
    live, source, fake, ai, clock = make(recheck=False)
    source.push(order(101, "Нужна плитка в ванной", grouped_id=7, has_media=True))
    for n in range(102, 109):
        source.push(order(n, "", grouped_id=7, has_media=True))
    step(live, clock)
    source.push(order(109, "Район Лимассол", date=NOW + 30))
    step(live, clock)
    assert "Район Лимассол" in edits_of(fake)[-1] and "…" not in edits_of(fake)[-1]
    assert len(fake.sent()) == 1


def test_old_journal_entries_are_still_read():
    from parser_core.models import Group

    group = Group([order(101)])
    assert group.pack().startswith("[") and Group.unpack(group.pack()) == group
    group.more = True
    assert Group.unpack(group.pack()).more


def make_two(first, second, history=()):
    """Two schemes with their own settings and Telegram bots on the same chat."""
    state, clock, source = State(), Clock(), TextsSource()
    runs, fakes, ais = [], [], []
    for number, settings in enumerate((first, second), 1):
        fake, ai = FakeTelegram(), PickyAI()
        bot = BotConfig(id=f"b{number}", chats=[CHAT_ID], bot_chat_id=CHAT, **settings)
        runs.append(BotRun(bot, Pipeline(bot, state, ai, retry_delays=(), clock=clock),
                           Outbox(fake.bot, state, CHAT, bot_id=bot.id, config=bot)))
        fakes.append(fake)
        ais.append(ai)
    live = Live(Config(bots=[r.config for r in runs]), state, source, runs,
                say=lambda text: None, chat_pause=0, clock=clock)
    asyncio.run(live.start())
    return live, source, fakes, ais, clock


def test_two_schemes_on_one_chat_follow_their_own_settings():
    live, source, (one, two), (ai_one, ai_two), clock = make_two(
        {"splice_max_messages": 2, "recheck_changes": True}, {"splice_max_seconds": 15})
    chatter(source, live, clock, 3)
    assert "часть 2\n…" in edits_of(one)[-1] and "часть 3" not in edits_of(one)[-1]
    assert ai_one.asked == [1, 2, 2]  # the first scheme asks again about «часть 2»
    assert "часть 2" in edits_of(two)[-1] and "…" not in edits_of(two)[-1]
    last = live.state.recent(1)[0]  # «часть 3» came too late for it: a message of its own
    assert (last["bot_id"], last["text"], last["reason"]) == ("b2", "часть 3", "too_short")
    assert ai_two.asked == [1, 2]


def test_only_the_scheme_that_watches_follows_edits_and_deletions():
    live, source, (one, two), ais, clock = make_two({"watch_changes": False}, {})
    first = order(101, "Нужна плитка в ванной")
    source.push(first)
    step(live, clock)
    edit(source, first, "Нужна плитка в ванной и на кухне")
    step(live, clock)
    source.delete(10, [101])
    step(live, clock)
    assert edits_of(one) == [] and len(edits_of(two)) == 2
    assert [live.state.entry(n)["deleted"] for n in (1, 2)] == [0, 1]


def test_missed_messages_are_cut_by_each_schemes_settings():
    live, source, (one, two), ais, clock = make_two(
        {"splice_max_messages": 2}, {"splice_max_seconds": 60})
    texts = {1: "Нужна плитка в ванной", 2: "часть 2", 3: "часть 3"}
    source.history = [order(100 + n, t, date=NOW - 200 + n * 25) for n, t in texts.items()]
    source.history.append(order(104, "Нужна плитка на кухне", date=NOW - 200 + 100))
    asyncio.run(live.catch_up())
    step(live, clock)
    [card] = one.sent()
    assert "часть 2\n…" in card["text"] and "часть 3" not in card["text"]
    assert ["часть 3" in c["text"] for c in two.sent()] == [True, False]
    assert "кухне" in two.sent()[1]["text"] and live.state.last_id(10) == 104
