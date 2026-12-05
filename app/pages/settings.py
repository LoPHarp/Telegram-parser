"""General settings, the same for all bots: behind the gear at the top."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from .. import icons, theme
from ..setup_steps import KeyStep, LoginStep
from ..widgets import Clickable, Page, ToggleRow, button, clear, label, plural, row, scrolled

SECTIONS = ("account", "key", "black", "computer")


class SettingsPage(Page):
    keep_awake = Signal(bool)
    back = Signal()

    def __init__(self, core, autostart):
        super().__init__(core, scroll=False)
        self.autostart = autostart
        self.box.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.box.addWidget(self.stack)
        self.data: dict = {}
        self.values: dict[str, QLabel] = {}
        self.sections: dict[str, QWidget] = {}
        self.step = None  # an open Step, if the section has one
        self.steps: dict[str, QWidget] = {}
        self.stack.addWidget(self._menu())
        for name in SECTIONS:
            self.sections[name] = getattr(self, f"_{name}")()
            self.stack.addWidget(self.sections[name])

    # --- the list of sections ---

    def _menu(self) -> QWidget:
        content = QWidget()
        box = QVBoxLayout(content)
        box.setContentsMargins(36, 22, 36, 30)
        box.setSpacing(10)
        box.addLayout(row(button(" Все схемы", "link", self.back.emit, "back"), None))
        box.addWidget(label("Общие настройки", "title"))
        box.addWidget(label("Они одинаковые для всех схем.", "muted"))
        box.addSpacing(8)
        for name, title in (("account", "Аккаунт Telegram"), ("key", "Ключ Anthropic"),
                            ("black", "Чёрный список"), ("computer", "Компьютер")):
            line = Clickable()
            inside = QHBoxLayout(line)
            inside.setContentsMargins(22, 15, 18, 15)
            inside.setSpacing(16)
            inside.addWidget(label(title, "strong"))
            inside.addStretch()
            self.values[name] = label("", "muted")
            inside.addWidget(self.values[name])
            arrow = QLabel()
            arrow.setPixmap(icons.pixmap("next", 18, theme.FAINT))
            inside.addWidget(arrow)
            line.clicked.connect(lambda n=name: self.open(n))
            box.addWidget(line)
        box.addStretch()
        return scrolled(content)

    def _section(self, title: str, text: str = "") -> tuple[QWidget, QVBoxLayout]:
        content = QWidget()
        box = QVBoxLayout(content)
        box.setContentsMargins(36, 22, 36, 30)
        box.setSpacing(16)
        box.addLayout(row(button(" Общие настройки", "link", self.close_section, "back"), None))
        box.addWidget(label(title, "title"))
        if text:
            box.addWidget(label(text, "muted", wrap=True))
        return scrolled(content), box

    def on_show(self) -> None:
        self.close_section()

    def on_hide(self) -> None:
        self._leave_step()

    def open(self, name: str) -> None:
        self._leave_step()
        self.stack.setCurrentWidget(self.sections[name])
        self.refresh()

    def close_section(self) -> None:
        self._leave_step()
        self.stack.setCurrentIndex(0)
        self.refresh()

    def refresh(self) -> None:
        self.core.ask(self, "settings", done=self.show_data)

    def _start_step(self, name: str) -> None:
        self._leave_step()
        self.step = self.steps[name]
        self.step.show()
        self.step.on_show()

    def _leave_step(self) -> None:
        if self.step:
            step, self.step = self.step, None
            step.on_hide()
            step.hide()

    def _step_done(self) -> None:
        self._leave_step()
        self.close_section()

    def on_event(self, kind: str, data) -> None:
        if self.step:
            self.step.on_event(kind, data)

    def show_data(self, data: dict) -> None:
        self.data = data
        number = len(data["blacklist"])
        for name, text in (
                ("account", data["account"] or "Не подключён"),
                ("key", "Сохранён" if data["has_key"] else "Нет ключа"),
                ("black", f"{number} {plural(number, 'человек', 'человека', 'человек')}"
                 if number else "Пусто")):
            self.values[name].setText(text)
        self.account_name.setText(data["account"] or "Аккаунт подключён")
        self.awake.toggle.set_quietly(data["keep_awake"])
        self.auto.toggle.set_quietly(self.autostart.enabled())
        self.auto.toggle.setEnabled(self.autostart.supported)
        self._show_black(data["blacklist"])

    def _save(self, **values) -> None:
        self.core.ask(self, "update", values, done=lambda _: self.refresh())

    # --- sections ---

    def _account(self) -> QWidget:
        area, box = self._section("Аккаунт Telegram",
                                  "С него программа читает чаты. Писать от его имени она не умеет.")
        self.account_name = label("", "strong")
        box.addWidget(self.account_name)
        step = self.steps["account"] = LoginStep(self.core)
        step.done.connect(self._step_done)
        step.hide()
        box.addLayout(row(button("Войти заново", "main",
                                 lambda: self._start_step("account")), None))
        box.addSpacing(10)
        box.addWidget(step)
        box.addStretch()
        return area

    def _key(self) -> QWidget:
        area, box = self._section(
            "Ключ Anthropic", "По нему нейросети читают сообщения. Расходы и пополнение счёта "
                              "смотрите на сайте Anthropic.")
        step = self.steps["key"] = KeyStep(self.core)
        step.done.connect(self._step_done)
        step.hide()
        box.addLayout(row(button("Заменить ключ", "", lambda: self._start_step("key")), None))
        box.addSpacing(10)
        box.addWidget(step)
        box.addStretch()
        return area

    def _black(self) -> QWidget:
        area, box = self._section(
            "Чёрный список",
            "Сообщения этих людей не получает ни одна схема. Сюда попадают те, "
            "у кого нажали «Реклама» под карточкой любой схемы.")
        self.black_list = QVBoxLayout()
        self.black_list.setSpacing(8)
        box.addLayout(self.black_list)
        box.addStretch()
        return area

    def _show_black(self, people: list[tuple[str, str]]) -> None:
        clear(self.black_list)
        if not people:
            self.black_list.addWidget(label("Пока никого.", "text"))
        for author_id, name in people:
            line = Clickable()
            line.setProperty("hover", False)
            line.setCursor(Qt.ArrowCursor)
            line.setFocusPolicy(Qt.NoFocus)
            inside = QHBoxLayout(line)
            inside.setContentsMargins(22, 12, 14, 12)
            inside.addWidget(label(name, "text"))
            inside.addStretch()
            inside.addWidget(button("Убрать", "small", lambda a=author_id: self.core.ask(
                self, "unblock", a, done=lambda _: self.refresh())))
            self.black_list.addWidget(line)

    def _computer(self) -> QWidget:
        area, box = self._section("Компьютер")
        self.auto = ToggleRow("Запускать вместе с Windows",
                              "" if self.autostart.supported else
                              "Работает в установленной программе на Windows.")
        self.auto.changed.connect(self.autostart.set)
        self.awake = ToggleRow("Не давать компьютеру засыпать",
                               "Пока компьютер спит, заказы не приходят.")
        self.awake.changed.connect(self._set_awake)
        box.addWidget(self.auto)
        box.addWidget(self.awake)
        box.addStretch()
        return area

    def _set_awake(self, on: bool) -> None:
        self.keep_awake.emit(on)
        self._save(keep_awake=on)

