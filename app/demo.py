"""The window with made-up data: python -m app.demo [folder for pictures].

Nothing here touches Telegram, the bot, the AI or the saved settings.
"""
import asyncio
import sys
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from parser_core.engine import UserError
from parser_core.lists import KEYWORDS

from . import system, theme
from .core import Core
from .window import Window


def _row(number, minutes, author, chat, text, title="", reason="", sent=False):
    return {"id": number, "date": int(time.time()) - minutes * 60, "author": author,
            "chat": chat, "text": text, "title": title, "sent": sent, "can_correct": not sent,
            "reason": reason or "Заказ, прислан вам"}


class DemoEngine:
    def __init__(self, emit, ready: bool = True):
        self.emit, self.ready = emit, ready
        self.status, self.problem = "working", ""
        self.values = {"catch_up": True, "catch_up_hours": 24, "keep_awake": True,
                       "keywords_enabled": False, "keywords": KEYWORDS[:60],
                       "stop_words": ["ищу работу", "маникюр", "няня", "аренда авто"],
                       "crew_description": "Берём любой ремонт, "
                                           "стройку и монтаж: электрика, сантехника, плитка, "
                                           "двери, мебель.\n\nНе берём: уборку и перевозки.",
                       "blacklist": [("user1", "Мастер на час 24/7"), ("user2", "Ремонт Люкс")],
                       "account": "Бригада", "spent": {"haiku": 0.21, "sonnet": 0.94},
                       "has_key": True, "has_bot": True}
        self.rows = [
            _row(9, 12, "Анна К.", "Ремонт и стройка", "Нужна бригада для полного ремонта трешки, "
                 "материалы закуплены", "Ремонт квартиры под ключ", sent=True),
            _row(8, 25, "Олег", "Соседи", "Всем доброе утро! Подскажите, где поменять деньги?",
                 reason="Человек не ищет исполнителя"),
            _row(7, 41, "Игорь", "Работа и услуги", "Разводка проводки с нуля в двухэтажном "
                 "коттедже", "Нужен электрик в новый дом", sent=True),
            _row(6, 55, "Мастер на час", "Работа и услуги", "Предлагаем все виды ремонта. Скидки! "
                 "Выезд бесплатный. Работаем без выходных по всему городу, опыт больше десяти "
                 "лет, есть отзывы и фотографии работ. Пишите в любое время, ответим сразу же и "
                 "рассчитаем стоимость вашего ремонта за пять минут.", reason="Похоже на рекламу"),
            _row(5, 130, "Мария", "Соседи", "Замена двух старых смесителей на новые, работа на "
                 "час-два", "Заменить смесители в ванной", sent=True),
            _row(4, 150, "Елена", "Мамы района", "Ищу няню на вечер пятницы",
                 reason="Не подходит бригаде"),
        ]
        self.list = [{"id": n, "title": t, "channel": c, "on": on} for n, (t, c, on) in enumerate((
            ("Ремонт и стройка", False, True), ("Работа и услуги", False, True),
            ("Соседи", False, True), ("Мамы района", False, False),
            ("Новости города", True, False), ("Барахолка", False, False),
            ("Земляки", False, False)))]

    async def open(self): ...

    async def close(self): ...

    async def home(self):
        return {"status": self.status, "problem": self.problem,
                "last_message": time.time() - 120,
                "counts": {"read": 1284, "dropped": 1276, "sent": 8},
                "orders": [r for r in self.rows if r["sent"]][:3]}

    async def journal(self, kind="all", before=None):
        return [r for r in self.rows if kind == "all" or r["sent"] == (kind == "orders")]

    async def was_order(self, number):
        return True

    async def export_now(self):
        raise UserError("Это выдуманные данные, файлов у них нет.")

    async def setup_state(self):
        return dict.fromkeys(("api", "login", "chats", "bot", "key"), self.ready)

    async def settings(self):
        return self.values

    async def update(self, values):
        self.values.update(values)

    async def unblock(self, author):
        self.values["blacklist"] = [p for p in self.values["blacklist"] if p[0] != author]

    async def chats(self):
        return self.list

    async def set_chat(self, number, on):
        self.list[number]["on"] = on

    async def set_paused(self, paused):
        self.status = "paused" if paused else "working"
        self.emit("status")

    async def set_api(self, number, text): ...

    async def start_login(self):
        self.emit("qr", "tg://login?token=" + "demo" * 12)

    async def send_password(self, password):
        self.emit("login_done")

    async def check_bot(self, token):
        asyncio.get_running_loop().call_later(
            0.2, lambda: self.emit("bot_chat", (1, "Заказы")))
        return "demo_orders_bot"

    async def choose_bot_chat(self, chat): ...

    async def cancel_setup(self): ...

    async def set_key(self, key): ...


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

    window.open(0)
    shot("01-home")
    engine.problem = "На счёте Anthropic закончились деньги. Заказы подождут пополнения."
    window.home.refresh()
    shot("02-home-problem")
    engine.problem = ""
    for number, status in enumerate(("paused", "offline", "login_lost"), 3):
        engine.status = status
        window.home.refresh()
        shot(f"0{number}-home-{status}")
    engine.status = "working"
    for number, name in ((1, "06-chats"), (2, "07-journal"), (3, "08-words"), (4, "09-settings")):
        window.open(number)
        shot(name)
    window.open(3)
    window.words.open(1)
    shot("08b-words-ignore")
    for number, name in enumerate(window.settings.sections, 10):
        window.settings.open(name)
        shot(f"{number}-settings-{name}")
    window.settings.open("account")
    window.settings._start_step("account")
    shot("17-settings-login")
    window._open_wizard(dict.fromkeys(("api", "login", "chats", "bot", "key"), False))
    for number, (name, step) in enumerate(window.wizard.steps):
        window.wizard._open(number)
        if name == "bot":
            step.connect_bot("1:demo")
        shot(f"{18 + number}-wizard-{name}")
    window.resize(960, 600)
    window.open(0)
    shot("25-home-small")


def main() -> int:
    app = QApplication(sys.argv[:1])
    theme.apply(app)
    engines = []
    core = Core(lambda emit: engines.append(DemoEngine(emit)) or engines[0])
    window = Window(core, NoAutostart())
    core.start()
    if len(sys.argv) > 1:
        window.resize(1180, 800)
        window.show()
        take_pictures(window, engines[0], Path(sys.argv[1]))
    else:
        window.quit.connect(app.quit)
        waker = system.quit_on_ctrl_c(app.quit)  # noqa: F841 (must stay alive)
        window.show()
        window.begin()
        app.exec()
    app.setProperty("leaving", True)
    core.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
