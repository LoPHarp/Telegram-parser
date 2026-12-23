import asyncio
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from parser_core import engine as engine_module
from parser_core.ai import AIBadAnswer, AIConfigError, AIUnavailable, Call
from parser_core.bot import BotError
from parser_core.clients import Found
from parser_core.config import load_config, update_config
from parser_core.engine import Engine, UserError, explain_ai
from parser_core.i18n import tr
from parser_core.paths import prepare
from test_live import CHAT_ID, FakeAI, FakeSource, order

SECRETS = {"telegram_session": "s", "bot_token": "123:abc", "anthropic_api_key": "k"}


class FakeSecrets(dict):
    set = dict.__setitem__


class Source(FakeSource):
    logged = True

    async def logged_in(self):
        return self.logged

    async def account_name(self):
        return "Заказы"

    def online(self):
        return True


class Client:
    def __init__(self, qr=None):
        self.session = SimpleNamespace(save=lambda: "new session")

    async def connect(self):
        pass

    async def disconnect(self):
        pass


class FakeBot:
    """Records what is sent; `updates` are handed out once."""

    def __init__(self, token="123:abc", bad=False):
        self.token, self.bad, self.sent, self.updates, self.closed = token, bad, [], [], False

    async def call(self, method, params=None, files=None, timeout=30):
        if self.bad:
            raise BotError("no", 401)
        if method == "getMe":
            return {"username": "test_bot"}
        if method == "getUpdates":
            updates, self.updates = self.updates, []
            if not updates:
                await asyncio.sleep(0.01)
            return updates
        self.sent.append((method, params))
        return {"message_id": len(self.sent)}

    async def close(self):
        self.closed = True


class World:
    def __init__(self, tmp_path, **settings):
        self.config_path = tmp_path / "config.json"
        values = {"api_id": 1, "api_hash": "a" * 32, "chats": [CHAT_ID], "bot_chat_id": 5,
                  "splice_quiet_seconds": 0}
        update_config(self.config_path, **(values | settings))
        self.source, self.ai, self.events, self.bots = Source(), FakeAI(), [], []
        self.ai.client = SimpleNamespace(models=SimpleNamespace(list=self.models))
        self.secrets, self.key_works = FakeSecrets(SECRETS), True
        self.engine = Engine(
            self.config_path, tmp_path / "state.db", lambda k, d=None: self.events.append((k, d)),
            secrets=self.secrets, client_factory=lambda config, session: Client(),
            bot_factory=self.bot, ai_factory=self.make_ai,
            source_factory=lambda client: self.source)

    def make_ai(self, keys):
        self.keys = keys
        return self.ai

    def bot(self, token):
        self.bots.append(FakeBot(token, bad=token == "bad"))
        return self.bots[-1]

    async def models(self, limit):
        if not self.key_works:
            response = httpx2.Response(401, request=httpx2.Request("GET", "https://x"))
            raise anthropic.AuthenticationError("no", response=response, body=None)

    async def until(self, condition, seconds=3):
        for _ in range(int(seconds / 0.01)):
            if condition():
                return
            await asyncio.sleep(0.01)
        raise AssertionError(f"not reached; status {self.engine.status}")

    async def status(self, name):
        await self.until(lambda: self.engine.status == name)

    @property
    def bot_id(self):
        """The bot made from the one-bot settings written above."""
        return self.engine.config.bots[0].id

    def run(self, scenario):
        async def main():
            await self.engine.open()
            try:
                await scenario(self.engine)
            finally:
                await self.engine.close()

        asyncio.run(main())


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def now_order(msg_id=101, text="Нужен мастер положить плитку в ванной", **extra):
    import time
    return order(msg_id, text, date=int(time.time()) - 5, **extra)


def test_reads_sends_and_shows_the_order(world):
    async def scenario(engine):
        await world.status("working")
        world.source.push(now_order())
        await world.until(lambda: any(m == "sendMessage" for b in world.bots for m, _ in b.sent))
        await world.until(lambda: ("decision", None) in world.events)
        home = await engine.home()
        assert home["account"] == "Заказы" and home["last_message"]
        [bot] = home["bots"]
        assert (bot["name"], bot["sent"], bot["chats"], bot["working"]) == ("Заказы", 1, 1, True)
        [row] = await engine.journal(world.bot_id, "orders")
        assert row["title"] == "Плитка"

    world.run(scenario)


def test_one_bot_settings_move_into_the_first_bot(world):
    async def scenario(engine):
        await world.status("working")
        assert world.secrets[f"bot_token:{world.bot_id}"] == "123:abc"
        saved = json.loads(world.config_path.read_text(encoding="utf-8"))
        assert "chats" not in saved and saved["bots"][0]["chats"] == [CHAT_ID]

    world.run(scenario)


def test_switched_off_bot_stops_reading(world):
    async def scenario(engine):
        await world.status("working")
        await engine.update_bot(world.bot_id, {"active": False})
        await world.status("idle")
        assert not (await engine.home())["bots"][0]["working"]
        await engine.update_bot(world.bot_id, {"active": True})
        await world.status("working")

    world.run(scenario)


def test_unfinished_setup_and_finishing_it(world):
    world.secrets.pop("anthropic_api_key")

    async def scenario(engine):
        await world.status("setup")
        assert (await engine.setup_state()) == {"api": True, "login": True, "key": False,
                                                "bot": True}
        world.key_works = False
        with pytest.raises(UserError, match="не подходит"):
            await engine.set_key("wrong")
        assert "anthropic_api_key" not in world.secrets
        world.key_works = True
        await engine.set_key(" good ")
        assert world.secrets["anthropic_api_key"] == "good"
        await world.status("working")

    world.run(scenario)


def test_lost_login_waits_for_a_new_one(world, monkeypatch):
    world.source.logged = False

    async def fake_qr(client, show_qr, ask_password):
        show_qr("tg://login")
        assert await ask_password(False) == "secret"

    monkeypatch.setattr(engine_module, "qr_login", fake_qr)

    async def scenario(engine):
        await world.status("login_lost")
        with pytest.raises(UserError, match="слетел"):
            await engine.chats(world.bot_id)
        await engine.start_login()
        await world.until(lambda: ("password", False) in world.events)
        assert ("qr", "tg://login") in world.events
        world.source.logged = True
        await engine.send_password("secret")
        await world.until(lambda: ("login_done", None) in world.events)
        assert world.secrets["telegram_session"] == "new session"
        await world.status("working")

    world.run(scenario)


def test_no_connection_is_shown_and_retried(world, monkeypatch):
    monkeypatch.setattr(engine_module, "RETRY_PAUSE", 0.05)
    tries = []

    async def broken():
        tries.append(1)
        if len(tries) < 3:
            raise ConnectionError
        return True

    world.source.logged_in = broken

    async def scenario(engine):
        await world.status("offline")
        await world.status("working")

    world.run(scenario)


def test_chats_are_switched_at_once(world):
    async def scenario(engine):
        await world.status("working")
        await engine.set_chat(world.bot_id, -1000000000099, True)
        assert len(world.source.listened) == 2
        assert len(load_config(world.config_path).bots[0].chats) == 2
        chats = await engine.chats(world.bot_id)
        assert [c["on"] for c in chats] == [True, True]
        await engine.set_chat(world.bot_id, CHAT_ID, False)
        assert [c.id for c in world.source.listened] == [-1000000000099]
        await engine.set_chat(world.bot_id, -1000000000099, False)
        await world.status("idle")

    world.run(scenario)


def test_bot_change_is_saved_only_when_finished(world):
    async def scenario(engine):
        await world.status("working")
        key = f"bot_token:{world.bot_id}"
        with pytest.raises(UserError, match="токен"):
            await engine.check_bot(world.bot_id, "bad")
        assert await engine.check_bot(world.bot_id, "456:def") == "test_bot"
        assert world.secrets[key] == "123:abc"
        world.bots[-1].updates = [{"update_id": 1, "message": {
            "chat": {"id": -77, "title": "Заказы"}, "from": {"first_name": "Иван"}}}]
        await world.until(lambda: ("bot_chat", (-77, "Заказы", None, "")) in world.events)
        await engine.choose_bot_chat(-77)
        assert world.secrets[key] == "456:def"
        assert load_config(world.config_path).bots[0].bot_chat_id == -77
        assert engine.outboxes[world.bot_id].chat_id == -77 and world.bots[0].closed
        world.source.push(now_order())  # cards go to the new place without a restart
        await world.until(lambda: any(p["chat_id"] == -77 for m, p in world.bots[-1].sent
                                      if p.get("reply_markup")))

    world.run(scenario)


async def connect(engine, bot_id, token, chat_id):
    """Connects a bot the way the window does: token, a message from the chat, the choice."""
    await engine.check_bot(bot_id, token)
    engine._bot_setup.updates = [{"update_id": 1, "message": {
        "chat": {"id": chat_id, "title": "Группа"}, "from": {"first_name": "Иван"}}}]
    for _ in range(300):  # the window waits for the chat to write, too
        if chat_id in engine._chat_titles:
            break
        await asyncio.sleep(0.01)
    await engine.choose_bot_chat(chat_id)


def test_second_bot_gets_its_own_cards(world):
    async def scenario(engine):
        await world.status("working")
        with pytest.raises(UserError, match="название"):
            await engine.add_bot("   ")
        second = await engine.add_bot("  Второй   бот ")
        assert (await engine.bot(second))["name"] == "Второй бот"
        assert (await engine.home())["bots"][1]["problem"] == "Бот не подключён"
        await connect(engine, second, "456:def", -88)
        assert (await engine.home())["bots"][1]["problem"] == "Не выбраны чаты"
        await engine.set_chat(second, CHAT_ID, True)
        await world.until(lambda: engine.live is not None and len(engine.live.bots) == 2)
        world.source.push(now_order())

        def cards_to(chat_id):
            return [p for b in world.bots for m, p in b.sent
                    if m == "sendMessage" and p["chat_id"] == chat_id and p.get("reply_markup")]

        await world.until(lambda: cards_to(5) and cards_to(-88))
        assert [len(await engine.journal(i)) for i in (world.bot_id, second)] == [1, 1]
        assert (await engine.bot(second))["destination"] == "@test_bot, чат «Группа»"

    world.run(scenario)


def test_two_schemes_share_one_telegram_bot(world):
    async def scenario(engine):
        await world.status("working")
        second = await engine.add_bot("Вторая")
        [place] = await engine.destinations(second)
        assert place["id"] == world.bot_id and "«Заказы»" in place["text"]
        await engine.use_destination(second, world.bot_id)
        assert world.secrets[f"bot_token:{second}"] == "123:abc"
        assert await engine.destinations(second) == []  # it already sends there
        assert engine.outboxes[second].bot is engine.outboxes[world.bot_id].bot
        assert len(engine._buttons) == 1  # one token: one listener for the buttons
        await engine.set_chat(second, CHAT_ID, True)
        await world.until(lambda: engine.live is not None and len(engine.live.bots) == 2)
        world.source.push(now_order())
        await world.until(lambda: len([m for m, p in world.bots[0].sent
                                       if m == "sendMessage" and p.get("reply_markup")]) == 2)

    world.run(scenario)


def test_deleted_bot_is_gone_with_its_token(world):
    async def scenario(engine):
        await world.status("working")
        await engine.delete_bot(world.bot_id)
        await world.status("idle")
        assert not any(k.startswith("bot_token:") for k in world.secrets)
        assert load_config(world.config_path).bots == []
        with pytest.raises(UserError, match="уже нет"):
            await engine.bot("whatever")

    world.run(scenario)


def test_rejected_message_can_be_sent_by_hand(world):
    async def scenario(engine):
        await world.status("working")
        world.source.push(now_order(text="Предлагаем ремонт, а ещё ищем плиточника"))
        await world.until(lambda: engine.state.counts(0)["read"] == 1)
        [row] = await engine.journal(world.bot_id, "dropped")
        assert row["reason"] == "Похоже на рекламу" and row["can_correct"]
        assert await engine.journal_counts(world.bot_id) == {"all": 1, "orders": 0,
                                                             "dropped": 1}
        assert await engine.was_order(row["id"])
        assert await engine.journal_counts(world.bot_id) == {"all": 1, "orders": 1,
                                                             "dropped": 0}
        assert (await engine.home())["bots"][0]["read"] == 1
        [row] = await engine.journal(world.bot_id, "orders")
        assert row["reason"].startswith("Вы отметили") and not row["can_correct"]
        assert engine.state.examples(world.bot_id) == [
            ("Предлагаем ремонт, а ещё ищем плиточника", "заказ")]
        with pytest.raises(UserError):
            await engine.was_order(row["id"])

    world.run(scenario)


def test_words_apply_at_once(world):
    async def scenario(engine):
        await world.status("working")
        await engine.update_bot(world.bot_id, {"keywords": ["шишка"], "keywords_enabled": True})
        filters = engine.live.bots[world.bot_id].pipeline.filters
        assert not filters.has_keywords("нужна плитка")
        saved = json.loads(world.config_path.read_text(encoding="utf-8"))
        assert saved["bots"][0]["keywords"] == ["шишка"]
        with pytest.raises(ValueError):
            await engine.update_bot(world.bot_id, {"api_hash": "x"})

    world.run(scenario)


def test_recheck_settings_of_a_scheme_are_saved_and_apply_at_once(world):
    async def scenario(engine):
        await world.status("working")
        before = await engine.bot(world.bot_id)
        assert before["recheck_changes"] is False and before["watch_changes"] is True
        assert (before["splice_max_seconds"], before["splice_max_messages"]) == (300, 5)
        await engine.update_bot(world.bot_id, {
            "recheck_changes": True, "watch_changes": False, "splice_max_seconds": 600,
            "splice_max_messages": 3})
        [saved] = json.loads(world.config_path.read_text(encoding="utf-8"))["bots"]
        assert saved["recheck_changes"] is True and saved["splice_max_seconds"] == 600
        live = engine.live.bots[world.bot_id].config
        assert live.recheck_changes is True and live.splice_max_messages == 3
        for wrong in ({"splice_max_seconds": 0}, {"splice_max_messages": 21}):
            with pytest.raises(UserError):
                await engine.update_bot(world.bot_id, wrong)

    world.run(scenario)


def test_ai_problems_in_plain_words():
    def words(*error):
        return tr(*explain_ai(AIConfigError(*error)))

    assert words("Your credit balance is too low", 400).startswith("На счёте Claude")
    assert words("invalid x-api-key", 401) == (
        "Ключ Claude не подходит. Проверьте его в общих настройках.")
    assert "На счёте OpenAI" in words("OpenAI: error 402", 402, "openai")
    assert "Gemini не работает в вашей стране" in words("x", 451, "google")
    assert "Модель GPT-6 Luna не принимает" in words("x", 404, "openai", "openai:gpt-6-luna")


def test_terminal_settings_are_brought_along_once(tmp_path):
    old, new = tmp_path / "project", tmp_path / "data"
    (old / "testdata/run").mkdir(parents=True)
    (old / "config.json").write_text("{}")
    (old / "testdata/run/state.db").write_bytes(b"db")
    prepare(new, old)
    assert (new / "config.json").read_text() == "{}" and (new / "state.db").exists()
    (new / "config.json").write_text('{"min_length": 5}')
    prepare(new, old)
    assert "5" in (new / "config.json").read_text()


def test_journal_files_are_written(world, tmp_path):
    async def scenario(engine):
        await world.status("working")
        world.source.push(now_order())
        await world.until(lambda: ("decision", None) in world.events)
        folder = await engine.export_now()
        assert folder == str(tmp_path / "journal")
        [line] = (tmp_path / "journal/orders.jsonl").read_text(encoding="utf-8").splitlines()
        steps = json.loads(line)["ai"]
        assert [step["block"] for step in steps] == ["Ищет исполнителя?", "Подходит ли заказ"]
        assert steps[1]["fields"]["заголовок"] == "Плитка"
        assert json.loads(line)["scheme"] == "Заказы"
        world.source.push(now_order(102, "Нужна няня на вечер сегодня", author="other"))
        await world.until(lambda: engine.state.counts(0)["read"] == 2)

    world.run(scenario)  # leaving the program brings the files up to date
    assert len((tmp_path / "journal/all.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_chain_is_saved_and_checked(world):
    async def scenario(engine):
        await world.status("working")
        blocks = (await engine.bot(world.bot_id))["blocks"]
        assert [b["model"] for b in blocks] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
        blocks[1]["model"] = "claude-opus-5-5"
        blocks[1]["fields"][0]["name"] = "  Заказ  "
        await engine.set_blocks(world.bot_id, blocks)
        saved = json.loads(world.config_path.read_text(encoding="utf-8"))["bots"][0]["blocks"]
        assert saved[1]["model"] == "claude-opus-5-5" and saved[1]["fields"][0]["name"] == "заказ"
        assert engine.live.bots[world.bot_id].config.blocks[1].model == "claude-opus-5-5"
        broken = [dict(blocks[0], prompt="  ")]
        with pytest.raises(UserError, match="Блок 1: напишите задание"):
            await engine.set_blocks(world.bot_id, broken)
        broken = [dict(blocks[1], conditions=[{"field": "нет такого", "op": "yes",
                                               "value": ""}])]
        with pytest.raises(UserError, match="условие"):
            await engine.set_blocks(world.bot_id, broken)
        assert len(engine.config.bots[0].blocks) == 2  # a refused chain changes nothing

    world.run(scenario)


def test_old_description_goes_into_the_second_block(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"bots": [{"id": "x", "name": "А",
                                          "crew_description": "Только плитка",
                                          "sonnet_min_confidence": 0.7}]}))
    [bot] = load_config(path).bots
    assert "Только плитка" in bot.blocks[1].prompt
    assert bot.blocks[1].conditions[1].value == "0.7"


def test_card_settings_are_saved(world):
    async def scenario(engine):
        await world.status("working")
        card = (await engine.bot(world.bot_id))["card"]
        assert card["photos"] and card["buttons"] and not card["files"]
        await engine.set_card(world.bot_id, {"template": "**{{заголовок}}**\n{{текст}}",
                                             "buttons": False})
        with pytest.raises(UserError, match="карточке"):
            await engine.set_card(world.bot_id, {"template": " "})
        saved = json.loads(world.config_path.read_text(encoding="utf-8"))["bots"][0]["card"]
        assert saved["template"].startswith("**") and not saved["buttons"]
        world.source.push(now_order())
        await world.until(lambda: any(m == "sendMessage" for b in world.bots for m, _ in b.sent))
        [card] = [p for b in world.bots for m, p in b.sent if m == "sendMessage"]
        assert card["text"].startswith("<b>Плитка</b>\n") and "reply_markup" not in card

    world.run(scenario)


def test_last_days_are_checked_again(world):
    import time as clock
    now = int(clock.time())
    world.source.history = [
        order(50, "Нужен электрик поменять проводку в квартире", date=now - 3600),
        order(51, "Предлагаем ремонт квартир, скидки", date=now - 7200, author="ad"),
        order(52, "Нужна плитка в ванной", date=now - 20 * 86400, author="old"),
    ]

    async def scenario(engine):
        with pytest.raises(UserError, match="на связи"):
            await engine.recheck_find(world.bot_id, 7)
        await world.status("working")
        found = await engine.recheck_find(world.bot_id, 7)
        assert (found["messages"], found["groups"], found["to_ai"]) == (2, 2, 1)
        assert 0 < found["cost"] < 0.05
        await engine.recheck_start(world.bot_id)
        await world.until(lambda: any(k == "recheck" and d["finished"] for k, d in world.events))
        [last] = [d for k, d in world.events if k == "recheck" and d["finished"]]
        assert (last["done"], last["sent"], last["error"]) == (2, 1, "")
        [card] = [p for b in world.bots for m, p in b.sent if m == "sendMessage"]
        assert "найдено при перепроверке" in card["text"]
        again = await engine.recheck_find(world.bot_id, 7)
        assert again["groups"] == 1  # the sent one is not offered twice
        with pytest.raises(UserError, match="найдите"):
            await engine.recheck_start("whatever")

    world.run(scenario)


def test_cards_go_to_a_topic_and_only_chosen_topics_are_read(world):
    async def scenario(engine):
        await world.status("working")
        await engine.check_bot(world.bot_id, "456:def")
        engine._bot_setup.updates = [{"update_id": 1, "message": {
            "chat": {"id": -90, "title": "Бригада"}, "from": {"first_name": "Иван"},
            "is_topic_message": True, "message_thread_id": 7,
            "reply_to_message": {"forum_topic_created": {"name": "Заказы"}}}}]
        await world.until(lambda: ("bot_chat", (-90, "Бригада", 7, "Заказы")) in world.events)
        await engine.choose_bot_chat(-90, 7)
        bot = engine.config.bots[0]
        assert (bot.bot_thread_id, bot.bot_topic_title) == (7, "Заказы")
        assert (await engine.bot(world.bot_id))["destination"] == \
            "@test_bot, чат «Бригада», тема «Заказы»"
        assert "user456" in engine.live.bots[world.bot_id].pipeline.filters.own_authors
        await engine.set_topics(world.bot_id, CHAT_ID, [5])
        world.source.push(now_order(101, topic_id=9))  # another topic: not read
        world.source.push(now_order(102, author="other", topic_id=5))
        await world.until(lambda: any(m == "sendMessage" and p.get("reply_markup")
                                      for b in world.bots for m, p in b.sent))
        [card] = [p for b in world.bots for m, p in b.sent
                  if m == "sendMessage" and p.get("reply_markup")]
        assert card["message_thread_id"] == 7 and card["chat_id"] == -90
        assert len(await engine.journal(world.bot_id)) == 1
        await engine.set_topics(world.bot_id, CHAT_ID, [])
        assert engine.config.bots[0].topics == {}

    world.run(scenario)


def test_own_cards_are_never_read_back(world):
    async def scenario(engine):
        await world.status("working")
        await engine.update_bot(world.bot_id, {"bot_check": False})
        world.source.push(now_order(author="user123", author_is_bot=True))  # our bot's card
        world.source.push(now_order(102, author="user999", author_is_bot=True))  # another bot
        await world.until(lambda: engine.state.counts(0)["read"] == 2)
        reasons = [r["reason"] for r in await engine.journal(world.bot_id)]
        # newest first: the other bot is let through, our own card is not read
        assert reasons == ["Заказ, прислан вам", "Служебное сообщение или бот"]

    world.run(scenario)


def test_prices_cache_and_statistics_are_kept_and_counted(world):
    import time as clock

    async def scenario(engine):
        await world.status("working")
        now = int(clock.time())
        for minute in range(30):
            call = Call("claude-sonnet-5-5", 1000, 100, 0, 0, "none", 5000)
            engine.state.add_call(now - 3600 + minute * 60, world.bot_id, None, 2, call,
                                  call.cost(), True)
        data = await engine.stats("all")
        [sonnet] = data["models"]
        assert sonnet["messages"] == 30 and sonnet["gaps"]["short"] == 29
        assert data["cost"] == pytest.approx(30 * (1000 * 2 + 100 * 10) / 1e6)
        [advice] = await engine.cache_advice()
        assert advice["best"] == "5m" and advice["current"] == "none"
        assert await engine.set_cache("claude-sonnet-5-5", advice["best"]) == 1
        saved = json.loads(world.config_path.read_text(encoding="utf-8"))
        assert [b["cache"] for b in saved["bots"][0]["blocks"]] == ["auto", "5m"]
        await engine.set_prices("claude-sonnet-5-5", {"input": "3,5"})
        prices = await engine.prices()
        assert prices["models"]["claude-sonnet-5-5"]["input"] == 3.5
        assert prices["models"]["claude-sonnet-5-5"]["output"] == 10
        assert engine.config.model_prices["claude-sonnet-5-5"] == {"input": 3.5}
        assert engine.live.bots[world.bot_id].pipeline.ai.prices["claude-sonnet-5-5"][
            "input"] == 3.5
        with pytest.raises(UserError):
            await engine.set_prices("claude-sonnet-5-5", {"input": "дорого"})
        view = {"kind": "minutes", "start": now - 3600}
        minutes = [sum(c for c, _ in b["models"].values())
                   for b in (await engine.timeline("today", view))["buckets"]]
        assert minutes[:30] == [1] * 30 and sum(minutes) == 30
        assert data["checked"] == 30 and data["recheck_on"] is False

    world.run(scenario)


class FakeCompany:
    """Stands for a client of one company in the lists of models."""

    def __init__(self, found=(), error=None):
        self.found, self.error = list(found), error

    async def models(self):
        if self.error:
            raise self.error
        return self.found


def test_keys_of_several_companies(world):
    luna = Found("gpt-6-luna")

    async def scenario(engine):
        await world.status("working")
        blocks = (await engine.bot(world.bot_id))["blocks"]
        mixed = [blocks[0], blocks[1] | {"model": "openai:gpt-6-luna"}]
        with pytest.raises(UserError, match="сначала добавьте ключ OpenAI"):
            await engine.set_blocks(world.bot_id, mixed)
        world.ai.others = {"openai": FakeCompany(error=AIConfigError("no", 401, "openai"))}
        with pytest.raises(UserError, match="не подходит"):
            await engine.set_key("bad", "openai")
        assert "openai_api_key" not in world.secrets
        world.ai.others["openai"] = FakeCompany([luna, Found("gpt-7-nova")])
        await engine.set_key(" good ", "openai")
        assert world.secrets["openai_api_key"] == "good"
        await engine.set_blocks(world.bot_id, mixed)
        await world.status("working")
        await world.until(lambda: world.keys == {"anthropic": "k", "openai": "good"})
        models = {m["id"]: m for m in await engine.models()}
        assert models["openai:gpt-7-nova"]["prices"] is None  # nobody told the price yet
        assert models["openai:gpt-6-luna"]["has_key"] and not models["xai:grok-4.7"]["has_key"]
        assert "openai:gpt-6.1-terra" not in models  # the company's own list is the truth
        with pytest.raises(UserError, match="нужен схемам: «Заказы»"):
            await engine.delete_key("openai")
        await engine.set_blocks(world.bot_id, blocks)
        await engine.delete_key("openai")
        assert "openai_api_key" not in world.secrets
        saved = json.loads((world.config_path.parent / "models.json").read_text())
        assert "good" not in json.dumps(saved)  # a key is never written beside the settings

    world.run(scenario)


def test_new_scheme_starts_with_the_company_that_has_a_key(world):
    world.secrets.pop("anthropic_api_key")
    world.secrets["google_api_key"] = "g"

    async def scenario(engine):
        new = await engine.add_bot("Реновация")
        about = await engine.bot(new)
        assert [b["model"] for b in about["blocks"]] == [
            "google:gemini-3.5-flash-lite", "google:gemini-3.8-flash"]
        assert about["new_model"] == "google:gemini-3.5-flash-lite"
        problems = {b["name"]: b["problem"] for b in (await engine.home())["bots"]}
        assert problems["Заказы"] == "Нет ключа Claude"  # its blocks still ask Claude

    world.run(scenario)


def test_lists_of_models_are_refreshed(world):
    world.secrets["openai_api_key"] = "o"
    router = [Found("openai/gpt-6-luna", {"input": 0.2, "output": 0.9, "cache_read": 0.02}),
              Found("mistralai/mistral-5-flash", {"input": 0.1, "output": 0.3})]

    async def scenario(engine):
        world.ai.others = {"openai": FakeCompany(error=AIUnavailable("down")),
                           "openrouter": FakeCompany(router)}
        assert await engine.refresh_models() == "OpenAI"
        models = {m["id"]: m for m in await engine.models()}
        assert models["openrouter:mistralai/mistral-5-flash"]["name"] == (
            "Mistral 5 Flash (OpenRouter)")
        assert models["openai:gpt-6-luna"]["prices"]["output"] == 0.9  # the price of today
        world.ai.others["openrouter"] = FakeCompany(error=AIUnavailable("must not be asked"))
        world.ai.others["openai"] = FakeCompany([Found("gpt-6-luna")])
        assert await engine.refresh_models() == ""  # OpenRouter's list is still fresh

    world.run(scenario)


def test_block_is_tried_on_the_sample(world):
    async def scenario(engine):
        await world.status("working")
        blocks = (await engine.bot(world.bot_id))["blocks"]
        result = await engine.try_block(blocks, 1)
        assert "реновацию под ключ" in world.ai.texts[-1]
        assert result["error"] == "" and result["passed"] and result["text"] == "ок"
        world.ai.failures = [AIBadAnswer("no", "m", Call("claude-haiku-5-5", 1000, 100))]
        result = await engine.try_block(blocks, 0)
        assert "не по форме" in result["error"] and result["cost"] > 0
        assert [c["rerun"] for c in engine.state.calls()][-1] == "bad"  # paid: it is counted
        world.ai.failures = [AIConfigError("no money", 402)]
        with pytest.raises(UserError, match="закончились деньги"):
            await engine.try_block(blocks, 0)

    world.run(scenario)


def test_bad_model_is_told_about(world):
    async def scenario(engine):
        await world.status("working")
        world.ai.failures = [AIBadAnswer("no", "claude-sonnet-5-5") for _ in range(2)]
        world.source.push(now_order())
        await world.until(lambda: "ai" in engine.problems)
        assert (await engine.home())["problem"].startswith("Модель Sonnet 5.5 отвечает не по")

    world.run(scenario)
