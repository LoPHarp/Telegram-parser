"""The account's chats with switches for one bot: used by the wizard and the bot's screen."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from parser_core.i18n import tr

from . import icons, theme
from .widgets import Flow, ToggleRow, button, clear, label, plural, scrolled


class ChatList(QWidget):
    changed = Signal(int)  # how many are on

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.bot_id = ""  # whose chats are switched
        self.rows: list[tuple[str, ToggleRow]] = []
        self._on: set[int] = set()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        self.search = QLineEdit(placeholderText=tr("Найти чат"))
        self.search.setProperty("kind", "search")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.MUTED, 20), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self._filter)
        self.count = label("", "muted")
        line = QHBoxLayout()
        line.addWidget(self.count)
        line.addStretch()
        self.again = button(tr("Обновить список"), "link", self.load)
        line.addWidget(self.again)
        self.message = label("", "muted", wrap=True)
        self.message.setAlignment(Qt.AlignTop)
        inner = QWidget()
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(8)
        self.area = scrolled(inner)
        box.addWidget(self.search)
        box.addLayout(line)
        box.addWidget(self.message)
        box.addWidget(self.area, 1)

    def load(self) -> None:
        self._say(tr("Загружаю список чатов…"))
        self.again.setEnabled(False)
        self.core.ask(self, "chats", self.bot_id, done=self.show_chats, failed=self._failed)

    def _failed(self, text: str) -> None:
        self.again.setEnabled(True)
        self._say(text)

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))
        self.area.setVisible(not text)

    def show_chats(self, chats: list[dict]) -> None:
        self.again.setEnabled(True)
        clear(self.list)
        self.rows = []
        self._on = {c["id"] for c in chats if c["on"]}
        self._say("" if chats else tr("В этом аккаунте пока нет групп и каналов. "
                                      "Вступите в них в Telegram и обновите список."))
        for chat in sorted(chats, key=lambda c: not c["on"]):
            kind = tr("Канал") if chat["channel"] else (
                tr("Группа с темами") if chat.get("topics") else tr("Группа"))
            line = ToggleRow(chat["title"], kind, chat["on"])
            line.changed.connect(lambda on, c=chat["id"], w=line: self._switch(c, on, w))
            self.rows.append((chat["title"].lower(), line))
            self.list.addWidget(line)
            if chat.get("topics"):
                line.topics = TopicChips(self.core, self, chat["id"], chat["topics"])
                line.topics.setVisible(chat["on"])
                line.layout().itemAt(0).layout().addWidget(line.topics)
                line.changed.connect(line.topics.setVisible)
        self.list.addStretch()
        self._filter(self.search.text())
        self._counted()

    def _switch(self, chat_id: int, on: bool, line: ToggleRow) -> None:
        def undo(text: str) -> None:
            line.toggle.set_quietly(not on)
            (self._on.discard if on else self._on.add)(chat_id)
            self._counted()

        (self._on.add if on else self._on.discard)(chat_id)
        self._counted()
        self.core.ask(self, "set_chat", self.bot_id, chat_id, on, failed=undo)

    def _counted(self) -> None:
        number = len(self._on)
        self.count.setText(tr("Слушаю {} {}", number, plural(number, 'чат', 'чата', 'чатов'))
                           if number else tr("Ни один чат не выбран"))
        self.changed.emit(number)

    def _filter(self, text: str) -> None:
        text = text.strip().lower()
        for title, line in self.rows:
            line.setVisible(text in title)


class TopicChips(QWidget):
    """Which topics of a group with topics the scheme reads: all, or the chosen ones."""

    def __init__(self, core, owner, chat_id: int, topics: list[dict]):
        super().__init__()
        self.core, self.owner, self.chat_id = core, owner, chat_id
        self.chosen = {t["id"] for t in topics if t["on"]}
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 8, 0, 0)
        box.setSpacing(6)
        self.hint = label("", "muted", wrap=True)
        box.addWidget(self.hint)
        holder = QWidget()
        flow = Flow(6)
        holder.setLayout(flow)
        self.all = button(tr("Все темы"), "chip", self._all)
        self.all.setCheckable(True)
        flow.addWidget(self.all)
        self.chips = {}
        for topic in topics:
            chip = button(topic["title"], "chip", lambda t=topic["id"]: self._toggle(t))
            chip.setCheckable(True)
            self.chips[topic["id"]] = chip
            flow.addWidget(chip)
        box.addWidget(holder)
        self._draw()

    def _draw(self) -> None:
        self.all.setChecked(not self.chosen)
        for topic, chip in self.chips.items():
            chip.setChecked(topic in self.chosen)
        self.hint.setText(tr("Читаю все темы. Нажмите на тему, чтобы читать только её.")
                          if not self.chosen else tr("Читаю только отмеченные темы."))

    def _toggle(self, topic: int) -> None:
        self.chosen ^= {topic}
        self._save()

    def _all(self) -> None:
        self.chosen = set()
        self._save()

    def _save(self) -> None:
        self._draw()
        self.core.ask(self, "set_topics", self.owner.bot_id, self.chat_id, sorted(self.chosen))
