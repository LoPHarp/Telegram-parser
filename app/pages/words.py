from PySide6.QtWidgets import QButtonGroup, QLineEdit, QStackedWidget, QVBoxLayout, QWidget

from ..widgets import Flow, Page, ToggleRow, button, clear, label, plural, row, scrolled


class WordList(QWidget):
    """Words as chips, with a field for a new one. Every change is saved at once."""

    def __init__(self, core, setting: str, example: str):
        super().__init__()
        self.core, self.setting = core, setting
        self.words: list[str] = []
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(14)
        self.field = QLineEdit(placeholderText=example)
        self.field.setMaxLength(60)
        self.field.returnPressed.connect(self.add)
        box.addLayout(row(self.field, button("Добавить", "main", self.add)))
        self.note = label("", "muted", wrap=True)
        box.addWidget(self.note)
        self.holder = QWidget()
        self.flow = Flow()
        self.holder.setLayout(self.flow)
        box.addWidget(self.holder)

    def show_words(self, words: list[str]) -> None:
        if words != self.words or not self.note.text():
            self.words = list(words)
            self._draw()
            self.note.setText("Нажмите на слово, чтобы убрать его." if words
                              else "Список пока пуст.")

    def add(self) -> None:
        word = " ".join(self.field.text().lower().split())
        if not word:
            return
        self.field.clear()
        if word in self.words:
            self.note.setText(f"«{word}» уже есть в списке.")
            return
        self.words = [word, *self.words]
        self._changed(f"Добавлено: «{word}».")

    def remove(self, word: str) -> None:
        self.words = [w for w in self.words if w != word]
        self._changed(f"Убрано: «{word}».")

    def _changed(self, text: str) -> None:
        self._draw()
        number = len(self.words)
        self.note.setText(f"{text} В списке {number} {plural(number, 'запись', 'записи', 'записей')}.")
        self.core.ask(self, "update", {self.setting: list(self.words)}, failed=self.note.setText)

    def _draw(self) -> None:
        clear(self.flow)
        for word in self.words:
            chip = button(f"{word}  ✕", "chip", lambda w=word: self.remove(w))
            chip.setToolTip("Убрать")
            self.flow.addWidget(chip)
        self.holder.updateGeometry()


class WordsPage(Page):
    def __init__(self, core):
        super().__init__(core, "Слова", scroll=False)
        self.switch = ToggleRow(
            "Включить фильтр по словам",
            "Тогда программа проверяет только сообщения, где есть слово из списка. "
            "Остальные пропускает, даже если это заказ.")
        self.switch.changed.connect(self._switched)
        self.hint = label("", "muted", wrap=True)
        self.search = WordList(core, "keywords", "Новое слово или его начало, например: плитк")
        self.ignore = WordList(core, "stop_words",
                               "Слово или словосочетание, например: ищу работу")
        self.stack = QStackedWidget()
        self.group = QButtonGroup(self)
        self.tabs = []
        for number, (name, parts) in enumerate((
                ("Искать", (self.switch, self.hint, self.search)),
                ("Игнорировать", (label(
                    "Если в сообщении есть что-то из этого списка, программа сразу его "
                    "пропускает. Можно писать начало слова: «уборк» найдёт и «уборка», "
                    "и «уборку». Осторожно: так можно потерять заказ.", "muted", wrap=True),
                    self.ignore)))):
            tab = button(name, "tab", lambda n=number: self.open(n))
            tab.setCheckable(True)
            self.group.addButton(tab)
            self.tabs.append(tab)
            content = QWidget()
            box = QVBoxLayout(content)
            box.setContentsMargins(0, 0, 8, 0)
            box.setSpacing(16)
            for part in parts:
                box.addWidget(part)
            box.addStretch()
            self.stack.addWidget(scrolled(content))
        self.tabs[0].setChecked(True)
        self.box.addLayout(row(*self.tabs, None, spacing=6))
        self.box.addWidget(self.stack, 1)

    def open(self, number: int) -> None:
        self.tabs[number].setChecked(True)
        self.stack.setCurrentIndex(number)

    def on_show(self) -> None:
        self.core.ask(self, "settings", done=self.show_data)

    def show_data(self, data: dict) -> None:
        self.switch.toggle.set_quietly(data["keywords_enabled"])
        self._state(data["keywords_enabled"])
        self.search.show_words(data["keywords"])
        self.ignore.show_words(data["stop_words"])

    def _state(self, on: bool) -> None:
        self.hint.setText("Фильтр включён." if on else
                          "Сейчас фильтр выключен: проверяются все сообщения.")

    def _switched(self, on: bool) -> None:
        self._state(on)
        self.core.ask(self, "update", {"keywords_enabled": on}, failed=self.hint.setText)
