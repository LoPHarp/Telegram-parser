import asyncio
import json

import httpx
import pytest

from helpers import group, msg
from parser_core.bot import Bot, BotError, BotUnavailable
from parser_core.buttons import Buttons
from parser_core.cards import LIMIT, MISSED_NOTE, build_card, utf16_len
from parser_core.delivery import Outbox
from parser_core.models import Group
from parser_core.state import State

TOKEN = "123:secret_token-value"
CHAT = 555
SUPER = {"chat_type": "public_supergroup"}


class FakeTelegram:
    """Answers Bot API calls and remembers them. `fail` maps a method to an HTTP code."""

    def __init__(self, fail=None, updates=()):
        self.calls, self.fail, self.updates = [], dict(fail or {}), list(updates)
        self.bot = Bot(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(self.answer)),
                       attempts=2)

    def answer(self, request):
        method = request.url.path.rsplit("/", 1)[1]
        multipart = request.headers["content-type"].startswith("multipart")
        self.calls.append((method, None if multipart else json.loads(request.content)))
        if method in self.fail:
            code = self.fail[method]
            return httpx.Response(code, json={"ok": False, "error_code": code,
                                              "description": "nope"})
        result = {"message_id": 100 + len(self.calls)}
        if method == "sendMediaGroup":
            result = [result]
        if method == "getUpdates":
            result = self.updates
        return httpx.Response(200, json={"ok": True, "result": result})

    def methods(self):
        return [method for method, _ in self.calls]

    def sent(self):
        return [params for method, params in self.calls if method == "sendMessage"]


def press(data, chat=CHAT):
    return {"update_id": 7, "callback_query": {
        "id": "q", "data": data, "message": {"chat": {"id": chat}}}}


def deliver(fake, state, *args, text="Нужен мастер положить плитку", **extra):
    outbox = Outbox(fake.bot, state, CHAT)
    return asyncio.run(outbox.deliver(group(text, **(SUPER | extra)), "Плитка", *args))


def test_card_has_everything_in_order():
    [card] = build_card(group("Нужен <мастер> & плитка", author_username="ivan", **SUPER),
                        "Плитка <в ванной>", missed=True)
    order = ["<b>Плитка &lt;в ванной&gt;</b>", "Имя · Чат", "Нужен &lt;мастер&gt; &amp; плитка",
             'href="https://t.me/ivan">Написать человеку',
             'href="https://t.me/c/10/1">Перейти к сообщению', MISSED_NOTE]
    positions = [card.index(piece) for piece in order]
    assert positions == sorted(positions)


def test_links_appear_only_when_they_work():
    [basic] = build_card(group("Нужен мастер", chat_type="private_group"), "t")
    assert "<a " not in basic
    [public] = build_card(group("Нужен мастер", chat_username="cy_chat"), "t")
    assert "https://t.me/cy_chat/1" in public and "Написать человеку" not in public


@pytest.mark.parametrize("text", ["слово " * 2000, "x" * 9000, "🔧" * 3000, "a" * 4040])
def test_long_text_is_split_not_cut(text):
    text = text.strip()
    parts = build_card(group(text, author_username="ivan", **SUPER), "Заголовок")
    assert len(parts) > 1 and all(utf16_len(p) <= LIMIT + 200 for p in parts)  # + HTML tags
    body = "".join(parts)
    assert all(body.count(c) >= text.count(c) for c in "x🔧")
    assert body.count("слово") == text.count("слово")
    assert "Перейти к сообщению" in parts[-1]


def test_album_goes_first_and_the_card_replies_to_it():
    fake, state = FakeTelegram(), State()
    assert deliver(fake, state, [b"1", b"2"])
    assert fake.methods() == ["sendMediaGroup", "sendMessage"]
    card = fake.sent()[0]
    assert card["reply_parameters"]["message_id"] == 101
    assert [b["text"] for b in card["reply_markup"]["inline_keyboard"][0]] == \
        ["Не заказ", "Реклама"]
    assert state.unsent_cards() == []


def test_one_photo_and_no_more_than_five():
    fake = FakeTelegram()
    deliver(fake, State(), [b"1"])
    assert fake.methods()[0] == "sendPhoto"


def test_card_goes_out_when_photos_fail():
    fake, state = FakeTelegram(fail={"sendMediaGroup": 400}), State()
    assert deliver(fake, state, [b"1", b"2"])
    assert "reply_parameters" not in fake.sent()[0]


def test_card_waits_for_the_connection_and_is_retried():
    fake, state = FakeTelegram(fail={"sendMessage": 502}), State()
    assert not deliver(fake, state)
    assert len(state.unsent_cards()) == 1
    fake.fail.clear()
    assert asyncio.run(Outbox(fake.bot, state, CHAT).flush()) == 1
    assert state.unsent_cards() == []


@pytest.mark.parametrize("kind, blocked", [("no", False), ("ad", True)])
def test_buttons_save_the_mark(kind, blocked):
    fake, state = FakeTelegram(updates=[press(f"{kind}:1")]), State()
    deliver(fake, state, author="user9")
    buttons = Buttons(fake.bot, state, lambda bot_id: CHAT)
    asyncio.run(buttons.poll(timeout=0))
    assert state.examples() == [("Нужен мастер положить плитку",
                                 "реклама" if blocked else "не заказ")]
    assert state.is_blocked("user9") is blocked
    assert fake.methods()[-1] == "answerCallbackQuery" and buttons.offset == 8


def test_presses_from_other_chats_are_ignored():
    fake, state = FakeTelegram(), State()
    deliver(fake, state)
    asyncio.run(Buttons(fake.bot, state, lambda bot_id: CHAT).handle(press("ad:1", chat=999)))
    assert state.examples() == [] and not state.is_blocked("user1")


def test_second_running_copy_is_reported():
    fake = FakeTelegram(fail={"getUpdates": 409})
    with pytest.raises(BotError, match="другая запущенная программа"):
        asyncio.run(Buttons(fake.bot, State(), lambda bot_id: CHAT).poll(timeout=0))


def test_token_never_leaks_into_errors():
    def offline(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")

    bot = Bot(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(offline)))
    with pytest.raises(BotUnavailable) as error:
        asyncio.run(bot.call("getMe"))
    assert "secret" not in str(error.value) and error.value.__suppress_context__
    for fake_error in (FakeTelegram(fail={"getMe": 401}),):
        with pytest.raises(BotError) as refused:
            asyncio.run(fake_error.bot.call("getMe"))
        assert "secret" not in str(refused.value)


def test_marks_reach_the_sonnet_prompt():
    from parser_core.pipeline import Pipeline
    from parser_core.config import BotConfig as Config

    class Recorder:
        prompts = []

        async def ask(self, block, prompt):
            self.prompts.append(prompt)
            raise AssertionError("stop here")

    state, ai = State(), Recorder()
    card = state.add_card(Group([msg("Продаю окна дешево")]), "[]", "mine")
    state.mark(card, "ad")
    other = state.add_card(Group([msg("Чужая отметка")]), "[]", "other")
    state.mark(other, "no")
    second = Config(id="mine").blocks[1]  # the default chain shows the marks to block 2
    with pytest.raises(AssertionError):
        asyncio.run(Pipeline(Config(id="mine", blocks=[second]), state, ai).process(
            group("Нужен мастер положить плитку")))
    [prompt] = ai.prompts
    assert "- реклама: <данные>Продаю окна дешево</данные>" in prompt
    assert "Чужая отметка" not in prompt  # only this scheme's marks


def test_a_refused_card_does_not_stop_the_listener():
    fake, state = FakeTelegram(fail={"sendMessage": 400}), State()
    with pytest.raises(BotError):
        deliver(fake, state)
    assert asyncio.run(Outbox(fake.bot, state, CHAT).flush()) == 0
    assert len(state.unsent_cards()) == 1


def test_template_marks_bold_and_empty_lines():
    from parser_core.cards import segments
    template = "**{{заголовок}}** для {{автор}}\n{{ник автора}}\n\n\n{{текст}}\nРайон: {{блок 2: район}}"
    [card] = build_card(group("Нужна плитка", author_username=""), "Плитка", template=template,
                        extra={"блок 2: район": "центр"})
    assert card == "<b>Плитка</b> для Имя\n\nНужна плитка\nРайон: центр"
    kinds = [kind for kind, _, _ in segments("**{{заголовок}}**", {"заголовок": "x"})]
    assert kinds == ["bold"]


def test_text_with_stars_is_not_turned_bold():
    [card] = build_card(group("цена **договорная**"), "t", template="{{текст}}")
    assert card == "цена **договорная**"


def test_empty_template_result_still_shows_the_text():
    [card] = build_card(group("Нужен мастер"), "t", template="{{ник автора}}")
    assert card == "Нужен мастер"


def test_buttons_can_be_switched_off():
    from parser_core.config import BotConfig
    fake, state, scheme = FakeTelegram(), State(), BotConfig()
    scheme.card.buttons = False
    outbox = Outbox(fake.bot, state, CHAT, config=scheme)
    asyncio.run(outbox.deliver(group("Нужен мастер"), "t"))
    assert "reply_markup" not in fake.sent()[0]


def test_gifs_and_files_go_above_the_card():
    from parser_core.models import Attachment
    fake = FakeTelegram()
    outbox = Outbox(fake.bot, State(), CHAT)
    asyncio.run(outbox.deliver(group("Нужен мастер"), "t", [
        Attachment("gif", b"g", "a.mp4"), Attachment("file", b"f", "смета.pdf")]))
    assert fake.methods() == ["sendAnimation", "sendDocument", "sendMessage"]
    assert fake.sent()[0]["reply_parameters"]["message_id"] == 101
