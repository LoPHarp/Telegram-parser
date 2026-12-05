"""First run: one question at a time."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from . import icons, theme
from .chat_list import ChatList
from .setup_steps import ApiStep, BotStep, KeyStep, LoginStep, Step
from .widgets import ToggleRow, button, label, row, scrolled


class WelcomeStep(Step):
    title = "Добро пожаловать"
    text = ("Программа читает ваши чаты в Telegram, находит заказы на ремонт и стройку "
            "и присылает их вам. Настроим её за несколько шагов.")

    def build(self) -> None:
        self.box.addLayout(row(button("Начать", "big", self.done.emit), None))


class ChatsStep(Step):
    title = "Где искать заказы"
    text = "Включите чаты, которые программа будет читать."

    def build(self) -> None:
        self.list = ChatList(self.core)
        self.list.setMinimumHeight(330)
        self.next = button("Дальше", "main", self.done.emit)
        self.next.setEnabled(False)
        self.list.changed.connect(lambda number: self.next.setEnabled(number > 0))
        self.box.addWidget(self.list, 1)
        self.box.addLayout(row(self.next, None))

    def on_show(self) -> None:
        super().on_show()
        self.list.load()


class FinishStep(Step):
    title = "Всё готово"
    text = "Осталось решить два вопроса. Потом их можно поменять в настройках."

    def __init__(self, core, autostart):
        self.autostart = autostart
        super().__init__(core)

    def build(self) -> None:
        self.auto = ToggleRow("Запускать вместе с Windows",
                              "" if self.autostart.supported else
                              "Работает в установленной программе на Windows.",
                              self.autostart.supported)
        self.auto.toggle.setEnabled(self.autostart.supported)
        self.awake = ToggleRow("Не давать компьютеру засыпать",
                               "Пока компьютер спит, заказы не приходят.", True)
        self.box.addWidget(self.auto)
        self.box.addWidget(self.awake)
        self.box.addLayout(row(button("Начать работу", "big", self._finish), None))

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
            ("chats", ChatsStep(core)), ("bot", BotStep(core)), ("key", KeyStep(core)),
            ("finish", FinishStep(core, autostart))]
        self.number = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(48, 34, 48, 24)
        brand = QLabel()
        brand.setPixmap(icons.pixmap("brand", 38, theme.BRONZE))
        self.progress = label("", "muted")
        outer.addLayout(row(brand, label("Telegram парсер", "brand"), None, self.progress))
        outer.addSpacing(20)
        self.stack = QStackedWidget()
        for _, step in self.steps:
            self.stack.addWidget(self._frame(step))
            step.done.connect(self._next)
        outer.addWidget(self.stack, 1)
        self.back = button(" Назад", "link", self._previous, "back")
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
        box.addWidget(label(step.title, "status"))
        box.addWidget(label(step.text, "muted", wrap=True))
        box.addSpacing(6)
        box.addWidget(step, 1)
        sides.addStretch(1)
        sides.addWidget(middle, 8)
        sides.addStretch(1)
        return scrolled(content)

    def begin(self, ready: dict) -> None:
        """Opens the first step that is not finished yet."""
        if not any(ready.values()):
            self._open(0)
            return
        names = [name for name, _ in self.steps]
        missing = next((n for n in names if n in ready and not ready[n]), "finish")
        self._open(names.index(missing))

    def _open(self, number: int) -> None:
        self._step().on_hide()
        self.number = number
        self.stack.setCurrentIndex(number)
        last = len(self.steps) - 1
        self.progress.setText(f"Шаг {number} из {last - 1}" if 0 < number < last else "")
        self.back.setVisible(0 < number < last)
        self._step().on_show()

    def _step(self) -> Step:
        return self.steps[self.number][1]

    def _next(self) -> None:
        if self.sender() not in (None, self._step()):
            return
        if self.number + 1 < len(self.steps):
            self._open(self.number + 1)
        else:
            self.finished.emit()

    def _previous(self) -> None:
        self._open(self.number - 1)

    def on_event(self, kind: str, data) -> None:
        self._step().on_event(kind, data)
