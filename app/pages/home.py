from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout

from .. import icons, theme
from ..widgets import (
    Clickable,
    Dot,
    Elided,
    Page,
    ago,
    button,
    card,
    clear,
    label,
    restyle,
    spaced,
)

# status: (title, colour, text under it, button)
STATUSES = {
    "working": ("Работает", theme.GREEN, "Жду новые сообщения", "pause"),
    "paused": ("Пауза", theme.YELLOW, "Пока пауза, заказы не приходят", "resume"),
    "connecting": ("Подключаюсь", theme.YELLOW, "Это займёт несколько секунд", "pause"),
    "offline": ("Нет связи", theme.RED,
                "Проверьте интернет. Программа продолжит сама, когда он появится", "pause"),
    "login_lost": ("Вход слетел", theme.RED,
                   "Войдите в Telegram заново, и заказы снова пойдут", "login"),
    "setup": ("Не настроено", theme.YELLOW, "Осталось закончить настройку", "setup"),
}
BUTTONS = {"pause": ("Пауза", "pause"), "resume": ("Продолжить", "play"),
           "login": ("Войти заново", ""), "setup": ("Закончить настройку", "")}


class HomePage(Page):
    action = Signal(str)  # pause, resume, login, setup
    open_orders = Signal()

    def __init__(self, core):
        super().__init__(core)
        self.box.setSpacing(0)
        self.dot = Dot()
        self.title = label("", "status")
        self.under = label("", "muted", wrap=True)
        self.main = button("", "big", lambda: self.action.emit(self._action))
        self.main.setIconSize(QSize(26, 26))
        self.main.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._action = "pause"

        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self.title)
        texts.addWidget(self.under)
        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(self.dot, 0, Qt.AlignTop)
        top.addLayout(texts, 1)
        top.addWidget(self.main, 0, Qt.AlignTop)
        self.box.addLayout(top)
        self.box.addSpacing(34)

        self.numbers = {}
        counters = QHBoxLayout()
        counters.setSpacing(20)
        for key, name in (("read", "Прочитано"), ("dropped", "Отсеяно"),
                          ("sent", "Отправлено вам")):
            caption, number = label(name, "caption"), label("0", "number")
            for text in (caption, number):
                text.setAlignment(Qt.AlignCenter)
            self.numbers[key] = number
            counters.addWidget(card(caption, number, spacing=4, margins=(12, 28, 12, 28)), 1)
        self.box.addWidget(label("Сегодня", "muted"))
        self.box.addSpacing(8)
        self.box.addLayout(counters)
        self.box.addSpacing(34)
        self.box.addWidget(label("Последние найденные заказы", "section"))
        self.box.addSpacing(14)
        self.orders = QGridLayout()
        self.orders.setHorizontalSpacing(20)
        for column in range(3):
            self.orders.setColumnStretch(column, 1)
        self.box.addLayout(self.orders, 1)
        self.box.addStretch()

        self._shown = None
        self._soon = QTimer(self, singleShot=True, interval=250)
        self._soon.timeout.connect(self.refresh)
        self._clock = QTimer(self, interval=20_000)
        self._clock.timeout.connect(self.refresh)
        self._clock.start()

    def on_show(self) -> None:
        self.refresh()

    def on_event(self, kind: str, data) -> None:
        if kind in ("status", "message", "decision") and not self._soon.isActive():
            self._soon.start()

    def refresh(self) -> None:
        self.core.ask(self, "home", done=self.show_data)

    def show_data(self, data: dict) -> None:
        title, color, under, self._action = STATUSES[data["status"]]
        if data["status"] == "working" and data["last_message"]:
            under = f"Последнее сообщение получено {ago(data['last_message'])}"
        problem = data["problem"] if data["status"] in ("working", "connecting") else ""
        self.dot.set_color(theme.YELLOW if problem else color)
        self.title.setText(title)
        self.under.setText(problem or under)
        restyle(self.under, "warn" if problem else "muted")
        text, icon = BUTTONS[self._action]
        self.main.setText(("  " if icon else "") + text)
        self.main.setIcon(icons.icon(icon, theme.TEXT, 26) if icon else QIcon())
        for key, number in self.numbers.items():
            number.setText(spaced(data["counts"][key]))
        self._show_orders(data["orders"])

    def _show_orders(self, orders: list[dict]) -> None:
        key = [(o["id"], o["title"], ago(o["date"])) for o in orders]
        if key == self._shown:
            return
        self._shown = key
        clear(self.orders)
        if not orders:
            empty = card(label("Здесь появятся заказы, как только программа их найдёт.", "muted"))
            self.orders.addWidget(empty, 0, 0, 1, 3)
        for column, order in enumerate(orders):
            box = Clickable()
            box.clicked.connect(self.open_orders)
            inside = QVBoxLayout(box)
            inside.setContentsMargins(22, 20, 22, 20)
            inside.setSpacing(8)
            who = " · ".join(filter(None, (order["author"], f"чат «{order['chat']}»",
                                           ago(order["date"]))))
            inside.addWidget(Elided(order["title"], "order", 2))
            inside.addWidget(Elided(who, "muted", 2))
            inside.addSpacing(4)
            inside.addWidget(Elided(order["text"], "text", 4))
            inside.addStretch()
            box.setMinimumHeight(220)
            box.setMaximumHeight(300)
            self.orders.addWidget(box, 0, column)
