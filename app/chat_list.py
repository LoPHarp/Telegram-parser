"""The account's chats with switches for one bot: used by the wizard and the bot's screen."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from . import icons, theme
from .widgets import ToggleRow, button, clear, label, plural, scrolled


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
        self.search = QLineEdit(placeholderText="Найти чат")
        self.search.setProperty("kind", "search")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.MUTED, 20), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self._filter)
        self.count = label("", "muted")
        line = QHBoxLayout()
        line.addWidget(self.count)
        line.addStretch()
        self.again = button("Обновить список", "link", self.load)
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
        self._say("Загружаю список чатов…")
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
        self._say("" if chats else "В этом аккаунте пока нет групп и каналов. "
                                   "Вступите в них в Telegram и обновите список.")
        for chat in sorted(chats, key=lambda c: not c["on"]):
            line = ToggleRow(chat["title"], "Канал" if chat["channel"] else "Группа", chat["on"])
            line.changed.connect(lambda on, c=chat["id"], w=line: self._switch(c, on, w))
            self.rows.append((chat["title"].lower(), line))
            self.list.addWidget(line)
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
        self.count.setText(f"Слушаю {number} {plural(number, 'чат', 'чата', 'чатов')}"
                           if number else "Ни один чат не выбран")
        self.changed.emit(number)

    def _filter(self, text: str) -> None:
        text = text.strip().lower()
        for title, line in self.rows:
            line.setVisible(text in title)
