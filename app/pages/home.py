"""The main screen: one card per scheme and a button to add another."""
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout

from parser_core.i18n import tr

from .. import motion, theme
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

COLUMNS = 3  # fewer when the window is narrow
GAP = 18


class BotCard(Clickable):
    """A scheme: name and switch, whether it works, cards sent and chats heard."""

    switched = Signal(bool)
    lifted = Signal()  # it is moving under the pointer

    def __init__(self, data: dict):
        super().__init__()
        self.data = data
        self.lift = 0.0  # 0…1: raised under the pointer
        self.glow = 0.0  # 0…1: an order has just come in
        self._lifting = None
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 22, 24, 22)
        box.setSpacing(10)
        self.name = Elided(data["name"], "botname", 2)
        self.toggle = Toggle(data["active"], tr("Схема включена"))
        self.toggle.setToolTip(tr("Включить или выключить схему"))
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
            color, text, kind = theme.FAINT, tr("Выключена"), "muted"
        elif data["working"]:
            color, text, kind = theme.GREEN, tr("Работает"), "good"
        else:
            color, text, kind = theme.FAINT, tr("Ждёт подключения"), "muted"
        dot.set_color(color)
        self.state = label(text, kind)
        state.addWidget(dot)
        state.addWidget(self.state, 1)
        box.addLayout(state)
        box.addStretch()
        numbers = QHBoxLayout()
        numbers.setSpacing(24)
        self.numbers = []
        for value, caption in ((data["sent"], tr("отправлено")),
                               (data["chats"], plural(data["chats"], "чат", "чата", "чатов")),
                               (data["read"], tr("обработано"))):
            column = QVBoxLayout()
            column.setSpacing(0)
            number = motion.Number(spaced(value))
            self.numbers.append(number)
            column.addWidget(number)
            column.addWidget(label(caption, "faint"))
            numbers.addLayout(column)
        numbers.addStretch()
        box.addLayout(numbers)

    def show_numbers(self, data: dict) -> bool:
        """New counts in the same card. False: something else has changed too."""
        counts = ("sent", "read")
        if any(data[k] != self.data[k] for k in data if k not in counts):
            return False
        sent, _, read = self.numbers
        sent.roll(spaced(data["sent"]), warm=data["sent"] > self.data["sent"])
        read.roll(spaced(data["read"]))
        self.data = data
        return True

    def set_glow(self, glow: float) -> None:
        if glow != self.glow:
            self.glow = glow
            self.update()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._raise(1.0)

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._raise(0.0)

    def _raise(self, to: float) -> None:
        if self._lifting:
            self._lifting.stop()
            self._lifting = None
        if not motion.enabled():
            self._set_lift(to)
            return
        start = self.lift

        def done() -> None:
            self._lifting = None

        self._lifting = motion.run(self, 180, lambda k: self._set_lift(start + (to - start) * k),
                                   done)

    def _set_lift(self, lift: float) -> None:
        self.lift = lift
        self.update()
        self.lifted.emit()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        edge = max(self.glow, 0.55 * self.lift)
        if edge > 0:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(motion.tint(theme.BRONZE_HOVER, edge), 1.6))
            p.setBrush(motion.tint(theme.BRONZE, 0.13 * self.glow))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)


class HomePage(Page):
    open_bot = Signal(str)
    add_bot = Signal()

    def __init__(self, core):
        super().__init__(core)
        self.add = button(tr("  Добавить схему"), "main", self.add_bot.emit, "plus")
        top = QHBoxLayout()
        top.addWidget(label(tr("Схемы"), "title"))
        top.addStretch()
        top.addWidget(self.add, 0, Qt.AlignVCenter)
        self.box.addLayout(top)
        self.box.addWidget(label(tr("Каждая схема слушает свои чаты, по-своему отбирает сообщения "
                                    "и присылает их через Telegram-бота. Одного бота можно "
                                    "подключить к нескольким схемам."), "muted", wrap=True))
        self.box.addSpacing(6)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(GAP)
        self.grid.setVerticalSpacing(GAP)
        self.box.addLayout(self.grid)
        self.box.addStretch()
        self.cards: list[BotCard] = []
        self.backdrop = motion.Backdrop(self, lambda: {c.data["id"]: c for c in self.cards})
        self._columns = 0
        self._shown = None
        self._soon = QTimer(self, singleShot=True)
        self._soon.timeout.connect(self.refresh)
        self._landing = False  # the numbers wait for an order that is still flying

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.backdrop.setGeometry(self.rect())
        self._place()

    def _place(self) -> None:
        """As many cards side by side as fit without cutting their numbers."""
        room = self.width() - 90  # the page's margins and the scroll bar
        widest = max((c.minimumSizeHint().width() for c in self.cards), default=1)
        columns = max(1, min(COLUMNS, (room + GAP) // (widest + GAP)))
        if not self.cards or columns == self._columns:
            return
        self._columns = columns
        for column in range(COLUMNS):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)
        for number, item in enumerate(self.cards):
            self.grid.addWidget(item, number // columns, number % columns)

    def on_show(self) -> None:
        self.refresh()

    def on_event(self, kind: str, data) -> None:
        if kind == "decision" and data:
            bot_id, reason = data
            order = reason == "sent"
            if self.backdrop.fly(bot_id, order):
                if order and not self._landing:
                    self._landing = True
                    self._soon.start(round(motion.FLIGHT * 1000))
                elif not self._soon.isActive():
                    self._soon.start(round(motion.FLIGHT * 1000))
                return
        if kind in ("status", "decision", "bots") and not self._soon.isActive():
            self._soon.start(250)

    def refresh(self) -> None:
        self._landing = False
        self.core.ask(self, "home", done=self.show_data)

    def show_data(self, data: dict) -> None:
        if data["bots"] == self._shown:
            return
        self._shown = data["bots"]
        if self.cards and [c.data["id"] for c in self.cards] == [b["id"] for b in data["bots"]] \
                and all(card.show_numbers(bot) for card, bot in zip(self.cards, data["bots"])):
            return
        clear(self.grid)
        self.cards = []
        self._columns = 0
        if not data["bots"]:
            self.grid.addWidget(card(label(tr("Схем пока нет. Нажмите «Добавить схему», чтобы "
                                              "создать первую."), "muted", wrap=True)),
                                0, 0, 1, COLUMNS)
            return
        for bot in data["bots"]:
            item = BotCard(bot)
            item.clicked.connect(lambda b=bot["id"]: self.open_bot.emit(b))
            item.switched.connect(lambda on, b=bot["id"], w=item: self._switch(b, on, w))
            item.lifted.connect(self.backdrop.update)
            self.cards.append(item)
        self._place()

    def _switch(self, bot_id: str, on: bool, item: BotCard) -> None:
        def undo(text: str) -> None:
            item.toggle.set_quietly(not on)

        self.core.ask(self, "update_bot", bot_id, {"active": on}, failed=undo)
