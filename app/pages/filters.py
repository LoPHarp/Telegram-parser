"""A bot's free filters: short messages, duplicates, advertisement and word lists."""
from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QLineEdit,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parser_core.i18n import tr

from ..widgets import Flow, Page, ToggleRow, button, clear, label, plural, row


class WordList(QWidget):
    """Words as chips, with a field for a new one. Every change is saved at once."""

    def __init__(self, core, setting: str, example: str):
        super().__init__()
        self.core, self.setting = core, setting
        self.bot_id = ""
        self.words: list[str] = []
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(14)
        self.field = QLineEdit(placeholderText=example)
        self.field.setMaxLength(60)
        self.field.returnPressed.connect(self.add)
        box.addLayout(row(self.field, button(tr("Добавить"), "main", self.add)))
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
            self.note.setText(tr("Нажмите на слово, чтобы убрать его.") if words
                              else tr("Список пока пуст."))

    def add(self) -> None:
        word = " ".join(self.field.text().lower().split())
        if not word:
            return
        self.field.clear()
        if word in self.words:
            self.note.setText(tr("«{}» уже есть в списке.", word))
            return
        self.words = [word, *self.words]
        self._changed(tr("Добавлено: «{}».", word))

    def remove(self, word: str) -> None:
        self.words = [w for w in self.words if w != word]
        self._changed(tr("Убрано: «{}».", word))

    def _changed(self, text: str) -> None:
        self._draw()
        number = len(self.words)
        self.note.setText(tr("{} В списке {} {}.", text, number,
                             plural(number, 'запись', 'записи', 'записей')))
        self.core.ask(self, "update_bot", self.bot_id, {self.setting: list(self.words)},
                      failed=self.note.setText)

    def _draw(self) -> None:
        clear(self.flow)
        for word in self.words:
            chip = button(f"{word}  ✕", "chip", lambda w=word: self.remove(w))
            chip.setToolTip(tr("Убрать"))
            self.flow.addWidget(chip)
        self.holder.updateGeometry()


class FiltersPage(Page):
    """Checks that cost nothing and run before the AI."""

    def __init__(self, core):
        super().__init__(core, tr("Фильтры"))
        self.bot_id = ""
        self.box.addWidget(label(tr("Бесплатные проверки до нейросетей. Выключенная проверка "
                                    "пропускает всё дальше."), "muted", wrap=True))
        self.bots = ToggleRow(tr("Сообщения ботов"),
                              tr("Пропускать то, что пишут боты. Карточки самой программы "
                                 "не читаются никогда, даже если это выключить: круга не будет."))
        self.bots.changed.connect(lambda on: self._save(bot_check=on))
        self.short = ToggleRow(tr("Короткие сообщения"),
                               tr("Пропускать сообщения, в которых меньше букв, чем здесь:"))
        self.short.changed.connect(lambda on: self._save(short_check=on))
        self.length = QSpinBox(minimum=1, maximum=500, suffix=tr(" симв."))
        self.length.setFixedWidth(150)
        self._length_timer = QTimer(self, singleShot=True, interval=600)
        self._length_timer.timeout.connect(lambda: self._save(min_length=self.length.value()))
        self.length.valueChanged.connect(lambda _: self._length_timer.start())
        self.short.layout().itemAt(0).layout().addLayout(row(self.length, None))
        self.duplicates = ToggleRow(tr("Дубли"), tr("Один и тот же текст из разных чатов присылать "
                                                "один раз за сутки."))
        self.duplicates.changed.connect(lambda on: self._save(duplicate_check=on))
        self.ads = ToggleRow(
            tr("Реклама"),
            tr(
                "Пропускать сообщения, похожие на рекламу: «предлагаем», "
                "«скидки», много ссылок и телефонов."
            ),
        )
        self.ads.changed.connect(lambda on: self._save(ad_check=on))
        for part in (self.bots, self.short, self.duplicates, self.ads):
            self.box.addWidget(part)

        self.box.addSpacing(10)
        self.box.addWidget(label(tr("Слова"), "section"))
        self.switch = ToggleRow(
            tr("Включить фильтр по словам"),
            tr("Тогда программа проверяет только сообщения, где есть слово из списка. "
               "Остальные пропускает, даже если это заказ."))
        self.switch.changed.connect(self._switched)
        self.hint = label("", "muted", wrap=True)
        self.search = WordList(core, "keywords", tr("Новое слово или его начало, например: плитк"))
        self.ignore = WordList(core, "stop_words",
                               tr("Слово или словосочетание, например: ищу работу"))
        self.stack = QStackedWidget()
        self.group = QButtonGroup(self)
        self.tabs = []
        for number, (name, parts) in enumerate((
                (tr("Искать"), (self.switch, self.hint, self.search)),
                (tr("Игнорировать"), (label(
                    tr("Если в сообщении есть что-то из этого списка, программа сразу его "
                       "пропускает. Можно писать начало слова: «уборк» найдёт и «уборка», "
                       "и «уборку». Осторожно: так можно потерять заказ."), "muted", wrap=True),
                    self.ignore)))):
            tab = button(name, "tab", lambda n=number: self.open(n))
            tab.setCheckable(True)
            self.group.addButton(tab)
            self.tabs.append(tab)
            content = QWidget()
            box = QVBoxLayout(content)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(16)
            for part in parts:
                box.addWidget(part)
            box.addStretch()
            self.stack.addWidget(content)
        self.tabs[0].setChecked(True)
        self.box.addLayout(row(*self.tabs, None, spacing=6))
        self.box.addWidget(self.stack)
        self.box.addStretch()

    def open(self, number: int) -> None:
        self.tabs[number].setChecked(True)
        self.stack.setCurrentIndex(number)

    def on_show(self) -> None:
        self.search.bot_id = self.ignore.bot_id = self.bot_id
        self.core.ask(self, "bot", self.bot_id, done=self.show_data)

    def show_data(self, data: dict) -> None:
        self.bots.toggle.set_quietly(data["bot_check"])
        self.short.toggle.set_quietly(data["short_check"])
        if not self._length_timer.isActive():  # a fresh change is not saved yet
            with QSignalBlocker(self.length):
                self.length.setValue(data["min_length"])
        self.length.setEnabled(data["short_check"])
        self.duplicates.toggle.set_quietly(data["duplicate_check"])
        self.ads.toggle.set_quietly(data["ad_check"])
        self.switch.toggle.set_quietly(data["keywords_enabled"])
        self._state(data["keywords_enabled"])
        self.search.show_words(data["keywords"])
        self.ignore.show_words(data["stop_words"])

    def _save(self, **values) -> None:
        if "short_check" in values:
            self.length.setEnabled(values["short_check"])
        self.core.ask(self, "update_bot", self.bot_id, values)

    def _state(self, on: bool) -> None:
        self.hint.setText(tr("Фильтр включён.") if on else
                          tr("Сейчас фильтр выключен: проверяются все сообщения."))

    def _switched(self, on: bool) -> None:
        self._state(on)
        self.core.ask(self, "update_bot", self.bot_id, {"keywords_enabled": on},
                      failed=self.hint.setText)
