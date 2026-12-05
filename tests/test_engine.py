import asyncio
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from parser_core import engine as engine_module
from parser_core.ai import AIConfigError
from parser_core.bot import BotError
from parser_core.config import load_config, update_config
from parser_core.engine import Engine, UserError, explain_ai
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
            bot_factory=self.bot, ai_factory=lambda config, key: self.ai,
            source_factory=lambda client: self.source)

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
        assert home["counts"] == {"read": 1, "sent": 1, "dropped": 0}
        assert home["orders"][0]["title"] == "Плитка" and home["last_message"]
        assert (await engine.settings())["account"] == "Заказы"

    world.run(scenario)


def test_pause_and_resume(world):
    async def scenario(engine):
        await world.status("working")
        await engine.set_paused(True)
        await world.until(lambda: engine.live is None)
        assert engine.status == "paused"
        await engine.set_paused(False)
        await world.status("working")

    world.run(scenario)


def test_unfinished_setup_and_finishing_it(world):
    world.secrets.pop("anthropic_api_key")

    async def scenario(engine):
        await world.status("setup")
        assert (await engine.setup_state()) == {"api": True, "login": True, "chats": True,
                                                "bot": True, "key": False}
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
            await engine.chats()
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
        await engine.set_chat(-1000000000099, True)
        assert len(world.source.listened) == 2
        assert len(load_config(world.config_path).chats) == 2
        await engine.set_chat(CHAT_ID, False)
        assert [c.id for c in world.source.listened] == [-1000000000099]
        await engine.set_chat(-1000000000099, False)
        await world.status("setup")

    world.run(scenario)


def test_bot_change_is_saved_only_when_finished(world):
    async def scenario(engine):
        await world.status("working")
        with pytest.raises(UserError, match="токен"):
            await engine.check_bot("bad")
        assert await engine.check_bot("456:def") == "test_bot"
        assert world.secrets["bot_token"] == "123:abc"
        world.bots[-1].updates = [{"update_id": 1, "message": {
            "chat": {"id": -77, "title": "Заказы"}, "from": {"first_name": "Иван"}}}]
        await world.until(lambda: ("bot_chat", (-77, "Заказы")) in world.events)
        await engine.choose_bot_chat(-77)
        assert world.secrets["bot_token"] == "456:def"
        assert load_config(world.config_path).bot_chat_id == -77
        assert engine.outbox.chat_id == -77 and world.bots[0].closed
        world.source.push(now_order())  # cards go to the new place without a restart
        await world.until(lambda: any(p["chat_id"] == -77 for m, p in world.bots[-1].sent
                                      if p.get("reply_markup")))

    world.run(scenario)


def test_rejected_message_can_be_sent_by_hand(world):
    async def scenario(engine):
        await world.status("working")
        world.source.push(now_order(text="Предлагаем ремонт, а ещё ищем плиточника"))
        await world.until(lambda: engine.state.counts(0)["read"] == 1)
        [row] = await engine.journal("dropped")
        assert row["reason"] == "Похоже на рекламу" and row["can_correct"]
        assert await engine.was_order(row["id"])
        [row] = await engine.journal("orders")
        assert row["reason"].startswith("Вы отметили") and not row["can_correct"]
        assert engine.state.examples() == [("Предлагаем ремонт, а ещё ищем плиточника", "заказ")]
        with pytest.raises(UserError):
            await engine.was_order(row["id"])

    world.run(scenario)


def test_words_apply_at_once(world):
    async def scenario(engine):
        await world.status("working")
        await engine.update({"keywords": ["шишка"], "keywords_enabled": True})
        assert not engine.live.pipeline.filters.has_keywords("нужна плитка")
        assert json.loads(world.config_path.read_text(encoding="utf-8"))["keywords"] == ["шишка"]

    world.run(scenario)


def test_spending_is_kept(world):
    async def scenario(engine):
        engine._spent("haiku", 0.01)
        engine._spent("haiku", 0.02)
        engine._spent("sonnet", 0.5)
        spent = (await engine.settings())["spent"]
        assert spent == pytest.approx({"haiku": 0.03, "sonnet": 0.5})

    world.run(scenario)


def test_ai_problems_in_plain_words():
    assert "деньги" in explain_ai(AIConfigError("Your credit balance is too low", 400))
    assert "Ключ" in explain_ai(AIConfigError("invalid x-api-key", 401))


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
        assert json.loads(line)["ai"]["title"] == "Плитка"
        world.source.push(now_order(102, "Нужна няня на вечер сегодня", author="other"))
        await world.until(lambda: engine.state.counts(0)["read"] == 2)

    world.run(scenario)  # leaving the program brings the files up to date
    assert len((tmp_path / "journal/all.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_empty_description_is_pointed_out(world):
    async def scenario(engine):
        await world.status("working")
        await engine.update({"crew_description": ""})
        assert "Опишите в настройках" in (await engine.home())["problem"]
        await engine.update({"crew_description": "Берём ремонт"})
        assert (await engine.home())["problem"] == ""

    world.run(scenario)
