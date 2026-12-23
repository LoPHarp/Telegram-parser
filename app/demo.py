"""The window with made-up data: python -m app.demo [folder for pictures] [language].

Nothing here touches Telegram, the bot, the AI or the saved settings.
"""
import asyncio
import sys
import time
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from parser_core.ai import Call
from parser_core.blocks import Block, default_blocks, estimate_cost
from parser_core.cards import CardSettings
from parser_core.catalog import Catalog
from parser_core.config import BotConfig, Config
from parser_core.engine import Engine, UserError
from parser_core.i18n import set_language, tr
from parser_core.lists import KEYWORDS
from parser_core.models import Group, Message
from parser_core.providers import COMPANIES
from parser_core.state import State

from . import system, theme
from .core import Core
from .window import Window


def _row(number, minutes, author, chat, text, title="", reason="", sent=False):
    return {"id": number, "date": int(time.time()) - minutes * 60, "author": author,
            "chat": chat, "text": text, "title": title, "sent": sent, "can_correct": not sent,
            "reason": reason or tr("Заказ, прислан вам")}


# the schemes ask models of different companies: every block may have its own
CHAINS = {"a": ("claude-haiku-5-5", "openai:gpt-6.1-terra"),
          "b": ("google:gemini-3.5-flash-lite", "claude-sonnet-5-6")}


def _bot(bot_id, name, chats, sent, active=True, has_bot=True, read=0):
    return {
        "id": bot_id,
        "name": name,
        "active": active,
        "chat_ids": set(chats),
        "sent": sent,
        "read": read,
        "has_bot": has_bot,
        "destination": tr("@demo_orders_bot, чат «Заказы»") if has_bot else "",
        "bot_check": True,
        "topics": {},
        "catch_up": True,
        "catch_up_hours": 24,
        "short_check": True,
        "min_length": 10,
        "duplicate_check": True,
        "ad_check": True,
        "keywords_enabled": False,
        "keywords": KEYWORDS[:60],
        "stop_words": [tr("ищу работу"), tr("маникюр"), tr("няня"), tr("аренда авто")],
        "card": asdict(CardSettings()),
        "watch_changes": True,
        "recheck_changes": False,
        "splice_max_seconds": 300,
        "splice_max_messages": 5,
        "new_model": COMPANIES["anthropic"].cheap,
        "blocks": [
            b.dump()
            for b in default_blocks(
                tr(
                    "Берём объекты под ключ: реновация, реставрация, строительство домов, "
                    "отделка квартир и офисов.\nНе берём: мелкий ремонт на час, уборку и "
                    "перевозки."
                ),
                *CHAINS.get(bot_id, CHAINS["a"]),
            )
        ],
    }


class DemoEngine:
    def __init__(self, emit, ready: bool = True):
        self.emit, self.ready = emit, ready
        self.status, self.problem = "working", ""
        self.values = {
            "keep_awake": True,
            "animations": True,
            "account": tr("Бригада"),
            "blacklist": [("user1", tr("Мастер на час 24/7")), ("user2", tr("Ремонт Люкс"))],
        }
        self.bots = [_bot("a", tr("Заказы"), {0, 1, 2, 7}, 128, read=48_312),
                     _bot("b", tr("Крупные объекты"), {0, 4}, 1_204, read=1_204_517),
                     _bot("c", tr("Реставрация"), {2, 3}, 0, active=False),
                     _bot("d", tr("Новая схема"), set(), 0, has_bot=False)]
        self.rows = [
            _row(
                9,
                12,
                tr("Анна К."),
                tr("Ремонт и стройка"),
                tr("Купили старый дом, ищем бригаду на реновацию под ключ. Проект готов, "
                   "начать хотим весной"),
                tr("Реновация дома под ключ"),
                sent=True,
            ),
            _row(
                8,
                25,
                tr("Олег"),
                tr("Соседи"),
                tr("Всем доброе утро! Подскажите, где поменять деньги?"),
                reason=tr("Человек не ищет исполнителя"),
            ),
            _row(
                7,
                41,
                tr("Игорь"),
                tr("Работа и услуги"),
                tr("Строим коттедж 180 кв.м, нужен подрядчик: фундамент, коробка, кровля"),
                tr("Построить коттедж 180 м²"),
                sent=True,
            ),
            _row(
                6,
                55,
                tr("Мастер на час"),
                tr("Работа и услуги"),
                tr(
                    "Предлагаем все виды ремонта. Скидки! "
                    "Выезд бесплатный. Работаем без выходных по всему городу, опыт больше десяти "
                    "лет, есть отзывы и фотографии работ. Пишите в любое время, ответим сразу же и "
                    "рассчитаем стоимость вашего ремонта за пять минут."
                ),
                reason=tr("Похоже на рекламу"),
            ),
            _row(
                5,
                130,
                tr("Мария"),
                tr("Соседи"),
                tr("Посоветуйте, кто возьмётся за реставрацию фасада: дом 1930-х, лепнина и окна"),
                tr("Реставрация фасада старого дома"),
                sent=True,
            ),
            _row(
                4,
                150,
                tr("Елена"),
                tr("Мамы района"),
                tr("Ищу няню на вечер пятницы"),
                reason=tr("Не подходит бригаде"),
            ),
        ]
        self.list = [{"id": n, "title": t, "channel": c} for n, (t, c) in enumerate((
            (tr("Ремонт и стройка"), False), (tr("Работа и услуги"), False), (tr("Соседи"), False),
            (tr("Мамы района"), False), (tr("Новости города"), True), (tr("Барахолка"), False),
            (tr("Земляки"), False), (tr("Бригада"), False)))]
        self.forum_topics = [(1, "General"), (7, tr("Заказы")), (9, tr("Тесты"))]
        self.config = Config()
        self.state = _made_up_calls()
        self.catalog = Catalog()  # what is built in: the real lists are not asked
        self.secrets = {COMPANIES[c].secret: "demo" for c in ("anthropic", "openai", "google")}
        self.live = None
        self._tell_blocks()

    def _tell_blocks(self) -> None:
        """The real code looks for the schemes and their models in the settings."""
        self.config.bots = [BotConfig(id=b["id"], name=b["name"],
                                      blocks=[Block.load(x) for x in b["blocks"]])
                            for b in self.bots]

    def _find(self, bot_id):
        for bot in self.bots:
            if bot["id"] == bot_id:
                return bot
        raise UserError(tr("Этой схемы уже нет."))

    async def open(self): ...

    # the statistics are counted by the real code, from made-up calls
    stats = Engine.stats
    timeline = Engine.timeline
    cache_advice = Engine.cache_advice
    prices = Engine.prices
    companies, models = Engine.companies, Engine.models
    _keys, _prices, _users_of = Engine._keys, Engine._prices, Engine._users_of

    async def set_prices(self, model, values):
        try:
            clean = {k: float(str(v).replace(",", ".")) for k, v in values.items() if str(v)}
        except ValueError:
            raise UserError(tr("Нужно число, например 0.10.")) from None
        self.config.model_prices[model] = self.config.model_prices.get(model, {}) | clean

    async def refresh_models(self, force=False):
        return ""

    async def try_block(self, blocks, index):
        await asyncio.sleep(0.8)
        block = Block.load(blocks[index])
        samples = {"bool": tr("да"), "number": "0.9", "choice": ""}
        named = {tr("заголовок"): tr("Реновация квартиры под ключ"),
                 tr("суть"): tr("85 кв.м: перегородки, электрика, санузел, полы. Старт в феврале"),
                 tr("вид работ"): tr("реновация")}
        lines = [f"{f.name}: " + (named.get(f.name) or (f.options[0] if f.options else
                                                       samples.get(f.kind, tr("нет данных"))))
                 for f in block.fields]
        return {"text": "\n".join(lines) if block.use_fields else tr("Нужна реновация под ключ"),
                "error": "", "refused": False, "passed": True, "why": "", "seconds": 1.4,
                "cost": estimate_cost([block], 1, 250, self._prices())}

    async def set_cache(self, model, mode):
        return 1

    async def close(self): ...

    async def home(self):
        bots = []
        for b in self.bots:
            problem = (tr("Бот не подключён") if not b["has_bot"] else
                       tr("Не выбраны чаты") if not b["chat_ids"] else "")
            bots.append({"id": b["id"], "name": b["name"], "active": b["active"],
                         "chats": len(b["chat_ids"]), "sent": b["sent"], "read": b["read"], "problem": problem,
                         "working": b["active"] and not problem and self.status == "working"})
        return {"status": self.status, "account": self.values["account"],
                "problem": self.problem, "last_message": time.time() - 120, "bots": bots}

    async def bot(self, bot_id):
        b = self._find(bot_id)
        return {**{k: v for k, v in b.items() if k != "chat_ids"}, "chats": len(b["chat_ids"])}

    async def add_bot(self, name):
        name = " ".join(name.split())
        if not name:
            raise UserError(tr("Напишите название схемы."))
        self.bots.append(_bot(f"n{len(self.bots)}", name, set(), 0, has_bot=False))
        self.emit("bots")
        return self.bots[-1]["id"]

    async def set_blocks(self, bot_id, blocks):
        for number, block in enumerate(blocks, 1):
            if not block["prompt"].strip():
                raise UserError(tr("Блок {}: напишите задание для нейросети.", number))
        self._find(bot_id)["blocks"] = blocks
        self._tell_blocks()
        self.emit("bots")

    async def recheck_find(self, bot_id, days):
        self._find(bot_id)
        return {"messages": 1284, "chats": 3, "groups": 1190, "to_ai": 214, "days": days,
                "cost": 0.38}

    async def recheck_start(self, bot_id):
        loop = asyncio.get_running_loop()
        for done in (1, 2, 3):
            loop.call_later(0.1 * done, lambda d=done: self.emit("recheck", {
                "bot": bot_id, "done": d, "total": 3, "sent": d // 2, "error": "",
                "finished": d == 3}))

    async def recheck_stop(self): ...

    async def set_card(self, bot_id, values):
        if "template" in values and not values["template"].strip():
            raise UserError(tr("Напишите, что будет в карточке."))
        self._find(bot_id)["card"].update(values)

    async def update_bot(self, bot_id, values):
        if "name" in values and not values["name"].strip():
            raise UserError(tr("Название не может быть пустым."))
        self._find(bot_id).update(values)
        self.emit("bots")

    async def destinations(self, bot_id):
        if self._find(bot_id)["has_bot"]:
            return []
        return [{"id": b["id"], "text": tr("{} (как в «{}»)", b['destination'], b['name'])}
                for b in self.bots if b["has_bot"]][:1]

    async def use_destination(self, bot_id, from_id):
        source = self._find(from_id)
        self._find(bot_id).update(has_bot=True, destination=source["destination"])
        self.emit("bots")

    async def delete_bot(self, bot_id):
        self.bots.remove(self._find(bot_id))
        self.emit("bots")

    async def journal(self, bot_id, kind="all", before=None):
        return [r for r in self.rows if kind == "all" or r["sent"] == (kind == "orders")]

    async def journal_counts(self, bot_id):
        sent = sum(r["sent"] for r in self.rows)
        return {"all": len(self.rows), "orders": sent, "dropped": len(self.rows) - sent}

    async def was_order(self, number):
        return True

    async def export_now(self):
        raise UserError(tr("Это выдуманные данные, файлов у них нет."))

    async def setup_state(self):
        return dict.fromkeys(("api", "login", "key", "bot"), self.ready)

    async def settings(self):
        return self.values | {"keys": [COMPANIES[c].name for c in self._keys()]}

    async def set_language(self, code):
        set_language(code)
        self.values["language"] = code

    async def update(self, values):
        self.values.update(values)

    async def unblock(self, author):
        self.values["blacklist"] = [p for p in self.values["blacklist"] if p[0] != author]

    async def chats(self, bot_id):
        bot = self._find(bot_id)
        picked = set(bot["topics"].get(str(7), []))
        return [{**chat, "on": chat["id"] in bot["chat_ids"],
                 "topics": [{"id": t, "title": name, "on": t in picked}
                            for t, name in self.forum_topics] if chat["id"] == 7 else []}
                for chat in self.list]

    async def set_topics(self, bot_id, chat_id, topics):
        bot = self._find(bot_id)
        if topics:
            bot["topics"][str(chat_id)] = topics
        else:
            bot["topics"].pop(str(chat_id), None)

    async def set_chat(self, bot_id, number, on):
        chosen = self._find(bot_id)["chat_ids"]
        (chosen.add if on else chosen.discard)(number)
        self.emit("bots")

    async def set_api(self, number, text): ...

    async def start_login(self):
        self.emit("qr", "tg://login?token=" + "demo" * 12)

    async def send_password(self, password):
        self.emit("login_done")

    async def check_bot(self, bot_id, token):
        asyncio.get_running_loop().call_later(
            0.2, lambda: self.emit("bot_chat", (1, tr("Бригада"), 7, tr("Заказы"))))
        return "demo_orders_bot"

    async def choose_bot_chat(self, chat, thread=None):
        for bot in self.bots:
            bot.update(has_bot=True, destination=tr("@demo_orders_bot, чат «Заказы»"))
        self.emit("bots")

    async def cancel_setup(self): ...

    async def set_key(self, key, company="anthropic"):
        self.secrets[COMPANIES[company].secret] = key

    async def delete_key(self, company):
        self.secrets.pop(COMPANIES[company].secret)


def _made_up_entry(state: State, ts: int, order: bool) -> int:
    message = Message(1, tr("Ремонт"), ts, ts, "user1", tr("Анна"), tr("Нужен мастер"))
    state.log(Group([message]), "ad_pattern", bot_id="a")  # one more, stopped for free
    return state.log(Group([message]), "sent" if order and ts % 3 == 0 else "ai_dropped",
                     bot_id="a")


def _made_up_calls() -> State:
    """Three days of work: the first model of a scheme looks at a message every few minutes,
    the second one more rarely."""
    import random

    state, now, rnd = State(), int(time.time()), random.Random(7)
    ts = now - 3 * 86400
    while ts < now:
        hour = time.localtime(ts).tm_hour
        ts += rnd.randint(40, 400) if 8 <= hour < 22 else rnd.randint(600, 3000)
        seeking = rnd.random() < 0.15
        entry = _made_up_entry(state, ts, seeking)
        scheme = "b" if rnd.random() < 0.3 else "a"
        cheap, smart = CHAINS[scheme]
        first = Call(cheap, 700, 20, 0, 0, "5m" if scheme == "a" else "none", 900)
        state.add_call(ts, scheme, entry, 1, first, first.cost(), seeking)
        if seeking:
            second = Call(smart, 3200, 180, 0, 0, "none", 6000)
            state.add_call(ts + 3, scheme, entry, 2, second, second.cost(), rnd.random() < 0.4)
            if rnd.random() < 0.25:
                state.add_call(ts + 200, scheme, entry, 2, second, second.cost(), True, "edit")
                state.add_change(ts + 200, scheme, 1, "edit", "sent", "sent", 2)
    for before, after, block in (("ai_dropped", "sent", 1), ("ai_dropped", "ai_dropped", 2),
                                 ("too_short", "sent", 0)):
        state.add_change(now - 5000, "a", 2, "glue", before, after, block)
    state.add_change(now - 4000, "a", 3, "delete", "sent", "sent")
    return state


class NoAutostart:
    supported = False

    def enabled(self):
        return False

    def set(self, on): ...


def wait(milliseconds: int) -> None:
    from PySide6.QtCore import QEventLoop

    loop = QEventLoop()
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def take_pictures(window: Window, engine: DemoEngine, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)

    def shot(name: str) -> None:
        wait(350)
        window.grab().save(str(folder / f"{name}.png"))

    every_screen(window, engine, shot)
    window.resize(960, 600)
    window.open_home()
    shot("25-home-small")


def every_screen(window: Window, engine: DemoEngine, shot) -> None:
    """Opens all the screens one by one and calls shot(name) on each."""
    window.open_home()
    window._refresh_status()
    shot("01-home")
    engine.problem = tr("На счёте {} закончились деньги. Заказы подождут пополнения.", "Claude")
    window._refresh_status()
    shot("02-home-problem")
    engine.problem = ""
    for number, status in enumerate(("offline", "login_lost", "idle"), 3):
        engine.status = status
        window._refresh_status()
        window.home.refresh()
        shot(f"0{number}-home-{status}")
    engine.status = "working"
    window._refresh_status()
    window.home.refresh()
    for number, name in enumerate(("chats", "filters", "blocks", "card", "journal", "settings")):
        window.open_bot("a", number)
        shot(f"{6 + number:02}-bot-{name}")
    window.bot.open(1)
    window.bot.filters.open(1)
    shot("07b-bot-filters-ignore")
    window.bot.open(2)
    window.bot.blocks.open_block(0)
    shot("08b-block-first")
    window.bot.blocks.open_block(1)
    shot("08c-block-second")
    window.bot.blocks.editor.try_model()
    wait(900)
    shot("08d-block-tried")
    window.bot.blocks.editor.pick_model.emit()
    shot("08e-models")
    window.bot.blocks.picker.show_company("google")
    shot("08f-models-one-company")
    window.bot.blocks._model_picked("google:gemini-3.8-flash")
    shot("08g-block-other-company")
    window.bot.blocks._model_picked(CHAINS["a"][1])
    window.bot.open(5)
    window.bot.settings.start_connecting()
    shot("11b-bot-connect")
    window._go(window.new_bot)
    shot("12-new-bot")
    for number, name in enumerate(window.settings.sections, 13):
        window.open_settings(name)
        shot(f"{number}-settings-{name}")
    window.open_settings("key")
    window.settings.open_key("google")
    shot("16b-settings-new-key")
    window.settings.show_awake(False)
    window.settings.open("computer")
    shot("16c-settings-may-sleep")
    window.settings.show_awake(True)
    window.open_settings()
    shot("17-settings")
    window.open_settings("account")
    window.settings._start_step("account")
    shot("18-settings-login")
    window._open_wizard(dict.fromkeys(("api", "login", "key", "bot"), False))
    for number, (name, step) in enumerate(window.wizard.steps):
        window.wizard._open(number)
        if name == "bot":
            step.connect_bot("1:demo")
        shot(f"{19 + number}-wizard-{name}")
    window._go(window.stats)
    wait(700)
    shot("27-statistics")
    window._go(window.cache)
    shot("28-cache")


def main() -> int:
    app = QApplication(sys.argv[:1])
    theme.apply(app)
    if len(sys.argv) > 2:
        set_language(sys.argv[2])
    engines = []
    core = Core(lambda emit: engines.append(DemoEngine(emit)) or engines[0])
    window = Window(core, NoAutostart(), lambda on: True)
    core.start()
    if len(sys.argv) > 1:
        window.resize(1180, 800)
        window.show()
        take_pictures(window, engines[0], Path(sys.argv[1]))
    else:
        window.quit.connect(lambda: app.quit())
        waker = system.quit_on_ctrl_c(app.quit)  # noqa: F841 (must stay alive)
        window.show()
        window.begin()
        app.exec()
    app.setProperty("leaving", True)
    core.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
