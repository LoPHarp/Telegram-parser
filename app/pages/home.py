"""The main screen: one card per scheme and a button to add another."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout

from .. import theme
from ..widgets import (
    Clickable,
    Dot,
    Elided,
    Page,
    Toggle,
    button,
    card,
    clear,
    label,
    plural,
    spaced,
)

COLUMNS = 3


class BotCard(Clickable):
    """A scheme: name and switch, whether it works, cards sent and chats heard."""

    switched = Signal(bool)

    def __init__(self, data: dict):
        super().__init__()
        self.data = data
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 22, 24, 22)
        box.setSpacing(10)
        self.name = Elided(data["name"], "botname", 2)
        self.toggle = Toggle(data["active"], "Схема включена")
        self.toggle.setToolTip("Включить или выключить схему")
        self.toggle.toggled.connect(self.switched.emit)
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(self.name, 1)
        top.addWidget(self.toggle, 0, Qt.AlignTop)
        box.addLayout(top)
        state = QHBoxLayout()
        state.setSpacing(6)
        dot = Dot(22)
        if data["problem"]:
            color, text, kind = theme.YELLOW, data["problem"], "warn"
        elif not data["active"]:
            color, text, kind = theme.FAINT, "Выключена", "muted"
        elif data["working"]:
            color, text, kind = theme.GREEN, "Работает", "good"
        else:
            color, text, kind = theme.FAINT, "Ждёт подключения", "muted"
        dot.set_color(color)
        self.state = label(text, kind)
        state.addWidget(dot)
        state.addWidget(self.state, 1)
        box.addLayout(state)
        box.addStretch()
        numbers = QHBoxLayout()
        numbers.setSpacing(24)
        self.numbers = []
        for value, caption in ((data["sent"], "отправлено"),
                               (data["chats"], plural(data["chats"], "чат", "чата", "чатов")),
                               (data["read"], "обработано")):
            column = QVBoxLayout()
            column.setSpacing(0)
            number = label(spaced(value), "count")
            self.numbers.append(number)
            column.addWidget(number)
            column.addWidget(label(caption, "faint"))
            numbers.addLayout(column)
        numbers.addStretch()
        box.addLayout(numbers)


class HomePage(Page):
    open_bot = Signal(str)
    add_bot = Signal()

    def __init__(self, core):
        super().__init__(core)
        self.add = button("  Добавить схему", "main", self.add_bot.emit, "plus")
        top = QHBoxLayout()
        top.addWidget(label("Схемы", "title"))
        top.addStretch()
        top.addWidget(self.add, 0, Qt.AlignVCenter)
        self.box.addLayout(top)
        self.box.addWidget(label("Каждая схема слушает свои чаты, по-своему отбирает сообщения "
                                 "и присылает их через Telegram-бота. Одного бота можно "
                                 "подключить к нескольким схемам.", "muted", wrap=True))
        self.box.addSpacing(6)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(18)
        for column in range(COLUMNS):
            self.grid.setColumnStretch(column, 1)
        self.box.addLayout(self.grid)
        self.box.addStretch()
        self.cards: list[BotCard] = []
        self._shown = None
        self._soon = QTimer(self, singleShot=True, interval=250)
        self._soon.timeout.connect(self.refresh)

    def on_show(self) -> None:
        self.refresh()

    def on_event(self, kind: str, data) -> None:
        if kind in ("status", "decision", "bots") and not self._soon.isActive():
            self._soon.start()

    def refresh(self) -> None:
        self.core.ask(self, "home", done=self.show_data)

    def show_data(self, data: dict) -> None:
        if data["bots"] == self._shown:
            return
        self._shown = data["bots"]
        clear(self.grid)
        self.cards = []
        if not data["bots"]:
            self.grid.addWidget(card(label("Схем пока нет. Нажмите «Добавить схему», чтобы "
                                           "создать первую.", "muted", wrap=True)),
                                0, 0, 1, COLUMNS)
            return
        for number, bot in enumerate(data["bots"]):
            item = BotCard(bot)
            item.clicked.connect(lambda b=bot["id"]: self.open_bot.emit(b))
            item.switched.connect(lambda on, b=bot["id"], w=item: self._switch(b, on, w))
            self.cards.append(item)
            self.grid.addWidget(item, number // COLUMNS, number % COLUMNS)

    def _switch(self, bot_id: str, on: bool, item: BotCard) -> None:
        def undo(text: str) -> None:
            item.toggle.set_quietly(not on)

        self.core.ask(self, "update_bot", bot_id, {"active": on}, failed=undo)
