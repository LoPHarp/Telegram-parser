"""First run: one question at a time."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parser_core.i18n import N_, tr

from . import icons, theme
from .chat_list import ChatList
from .setup_steps import ApiStep, BotStep, KeyStep, LoginStep, Step
from .widgets import LanguageButton, ToggleRow, button, label, row, scrolled


class WelcomeStep(Step):
    title = N_("Добро пожаловать")
    text = N_("Программа читает ваши чаты в Telegram, находит в них заказы и присылает их "
              "вам через бота. Настроим её за несколько шагов.")

    def build(self) -> None:
        self.box.addLayout(row(button(tr("Начать"), "big", self.done.emit), None))


class NewBotStep(Step):
    title = N_("Первая схема")
    text = N_("Схема слушает выбранные чаты, отбирает из них заказы и присылает через "
              "Telegram-бота. Потом можно добавить ещё. Как назовём первую?")
    created = Signal(str)

    def build(self) -> None:
        self.name = QLineEdit(placeholderText=tr("Например: Заказы"))
        self.name.setMaxLength(60)
        self.name.returnPressed.connect(self.save)
        self.box.addWidget(self.name)
        self.next = button(tr("Дальше"), "main", self.save)
        self.box.addLayout(row(self.next, None))

    def save(self) -> None:
        self.next.setEnabled(False)
        self.core.ask(self, "add_bot", self.name.text(), done=self._made,
                      failed=lambda text: (self.next.setEnabled(True), self.error.setText(text)))

    def _made(self, bot_id: str) -> None:
        self.next.setEnabled(True)
        self.name.clear()
        self.created.emit(bot_id)
        self.done.emit()


class ChatsStep(Step):
    title = N_("Где искать заказы")
    text = N_("Включите чаты, которые будет читать эта схема.")

    def build(self) -> None:
        self.list = ChatList(self.core)
        self.list.setMinimumHeight(330)
        self.next = button(tr("Дальше"), "main", self.done.emit)
        self.next.setEnabled(False)
        self.list.changed.connect(lambda number: self.next.setEnabled(number > 0))
        self.box.addWidget(self.list, 1)
        self.box.addLayout(row(self.next, None))

    def on_show(self) -> None:
        super().on_show()
        self.list.load()


class FinishStep(Step):
    title = N_("Всё готово")
    text = N_("Осталось решить два вопроса. Потом их можно поменять в настройках.")

    def __init__(self, core, autostart):
        self.autostart = autostart
        super().__init__(core)

    def build(self) -> None:
        self.auto = ToggleRow(tr("Запускать вместе с Windows"),
                              "" if self.autostart.supported else
                              tr("Работает в установленной программе на Windows."),
                              self.autostart.supported)
        self.auto.toggle.setEnabled(self.autostart.supported)
        self.awake = ToggleRow(tr("Не давать компьютеру засыпать"),
                               tr("Пока компьютер спит, заказы не приходят."), True)
        self.box.addWidget(self.auto)
        self.box.addWidget(self.awake)
        self.box.addLayout(row(button(tr("Начать работу"), "big", self._finish), None))

    def _finish(self) -> None:
        self.autostart.set(self.auto.toggle.isChecked())
        self.core.ask(self, "update", {"keep_awake": self.awake.toggle.isChecked()},
                      done=lambda _: self.done.emit(), failed=self.error.setText)


class Wizard(QWidget):
    finished = Signal()

    def __init__(self, core, autostart):
        super().__init__()
        self.core = core
        self.setObjectName("wizard")
        self.setAttribute(Qt.WA_StyledBackground)
        self.steps: list[tuple[str, Step]] = [
            ("welcome", WelcomeStep(core)), ("api", ApiStep(core)), ("login", LoginStep(core)),
            ("key", KeyStep(core)), ("newbot", NewBotStep(core)), ("bot", BotStep(core)),
            ("chats", ChatsStep(core)), ("finish", FinishStep(core, autostart))]
        self.number = 0
        self.skip: set[str] = set()  # steps already done before the wizard opened
        self.steps[4][1].created.connect(self._bot_made)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(48, 34, 48, 24)
        brand = QLabel()
        brand.setPixmap(icons.pixmap("brand", 38, theme.BRONZE))
        self.progress = label("", "muted")
        self.language = LanguageButton()  # only on the first step: a switch starts anew
        outer.addLayout(row(brand, label(tr("Telegram парсер"), "brand"), None, self.progress,
                          self.language))
        outer.addSpacing(20)
        self.stack = QStackedWidget()
        for _, step in self.steps:
            self.stack.addWidget(self._frame(step))
            step.done.connect(self._next)
        outer.addWidget(self.stack, 1)
        self.back = button(tr(" Назад"), "link", self._previous, "back")
        outer.addLayout(row(self.back, None))

    @staticmethod
    def _frame(step: Step) -> QWidget:
        content = QWidget()
        sides = QHBoxLayout(content)
        sides.setContentsMargins(0, 0, 0, 0)
        middle = QWidget()
        middle.setMaximumWidth(760)
        box = QVBoxLayout(middle)
        box.setSpacing(16)
        box.addWidget(label(tr(step.title), "status"))
        box.addWidget(label(tr(step.text), "muted", wrap=True))
        box.addSpacing(6)
        box.addWidget(step, 1)
        sides.addStretch(1)
        sides.addWidget(middle, 8)
        sides.addStretch(1)
        return scrolled(content)

    def begin(self, ready: dict) -> None:
        """Opens the first step that is not finished yet.

        ready: api, login, key and bot (at least one bot exists). An existing bot is
        connected and given chats on its own screen, not here.
        """
        self.skip = {"newbot", "bot", "chats"} if ready.get("bot") else set()
        if not any(ready.values()):
            self._open(0)
            return
        names = [name for name, _ in self.steps]
        wanted = {**ready, "newbot": ready.get("bot", False)}
        missing = next((n for n in names if n in wanted and n != "bot" and not wanted[n]),
                       "finish")
        self._open(names.index(missing))

    def _bot_made(self, bot_id: str) -> None:
        self.steps[5][1].bot_id = bot_id
        self.steps[6][1].list.bot_id = bot_id

    def _open(self, number: int) -> None:
        self._step().on_hide()
        self.number = number
        self.stack.setCurrentIndex(number)
        last = len(self.steps) - 1
        self.progress.setText(tr("Шаг {} из {}", number, last - 1) if 0 < number < last else "")
        self.back.setVisible(0 < number < last)
        self.language.setVisible(number == 0)
        self._step().on_show()

    def _step(self) -> Step:
        return self.steps[self.number][1]

    def _next(self) -> None:
        if self.sender() not in (None, self._step()):
            return
        following = self.number + 1
        while following < len(self.steps) - 1 and self.steps[following][0] in self.skip:
            following += 1
        if following < len(self.steps):
            self._open(following)
        else:
            self.finished.emit()

    def _previous(self) -> None:
        earlier = self.number - 1
        # a made bot is not made twice: going back from its connection skips the name
        while earlier > 0 and (self.steps[earlier][0] in self.skip
                               or self.steps[earlier][0] == "newbot" and self.steps[5][1].bot_id):
            earlier -= 1
        self._open(earlier)

    def on_event(self, kind: str, data) -> None:
        self._step().on_event(kind, data)
