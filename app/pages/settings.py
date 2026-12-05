from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import icons, theme
from ..setup_steps import BotStep, KeyStep, LoginStep
from ..widgets import (
    Clickable,
    Page,
    ToggleRow,
    button,
    clear,
    label,
    plural,
    restyle,
    row,
    scrolled,
)

SECTIONS = ("crew", "bot", "account", "key", "missed", "black", "computer")


class SettingsPage(Page):
    keep_awake = Signal(bool)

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
        box.setContentsMargins(36, 34, 36, 30)
        box.setSpacing(10)
        box.addWidget(label("Настройки", "title"))
        box.addSpacing(8)
        for name, title in (("crew", "Описание бригады"), ("bot", "Куда присылать заказы"),
                            ("account", "Аккаунт Telegram"), ("key", "Ключ и расходы"),
                            ("missed", "Пропущенные сообщения"), ("black", "Чёрный список"),
                            ("computer", "Компьютер")):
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
        box.addLayout(row(button(" Настройки", "link", self.close_section, "back"), None))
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
        spent = sum(data["spent"].values())
        number = len(data["blacklist"])
        for name, text in (
                ("bot", "Подключено" if data["has_bot"] else "Не подключено"),
                ("account", data["account"]),
                ("key", f"≈ {money(spent)} в этом месяце" if data["has_key"] else "Нет ключа"),
                ("missed", f"За {data['catch_up_hours']} ч" if data["catch_up"] else "Выключено"),
                ("black", f"{number} {plural(number, 'человек', 'человека', 'человек')}"
                 if number else "Пусто")):
            self.values[name].setText(text)
        if not self.crew_text.hasFocus():
            self.crew_text.setPlainText(data["crew_description"])
            self.crew_note.clear()
        self.account_name.setText(data["account"] or "Аккаунт подключён")
        self.missed_on.toggle.set_quietly(data["catch_up"])
        if not self._hours_timer.isActive():  # a fresh change is not saved yet
            with QSignalBlocker(self.missed_hours):
                self.missed_hours.setValue(data["catch_up_hours"])
        self.missed_hours.setEnabled(data["catch_up"])
        self.awake.toggle.set_quietly(data["keep_awake"])
        self.auto.toggle.set_quietly(self.autostart.enabled())
        self.auto.toggle.setEnabled(self.autostart.supported)
        self.spent_text.setText(
            f"В этом месяце потрачено примерно {money(spent)}\n"
            f"Первая проверка: {money(data['spent'].get('haiku', 0))}\n"
            f"Подробная проверка: {money(data['spent'].get('sonnet', 0))}")
        self._show_black(data["blacklist"])

    def _save(self, **values) -> None:
        self.core.ask(self, "update", values, done=lambda _: self.refresh())

    # --- sections ---

    def _crew(self) -> QWidget:
        area, box = self._section(
            "Описание бригады",
            "Напишите простыми словами, за какую работу вы берётесь и за какую нет. "
            "По этому тексту программа решает, подходит ли вам заказ.")
        self.crew_text = QPlainTextEdit()
        self.crew_text.setMinimumHeight(280)
        self.crew_note = label("", "good")
        box.addWidget(self.crew_text, 1)
        box.addLayout(row(button("Сохранить", "main", self._save_crew), self.crew_note, None))
        return area

    def _save_crew(self) -> None:
        text = self.crew_text.toPlainText().strip()
        restyle(self.crew_note, "good" if text else "error")
        if not text:
            self.crew_note.setText("Описание не может быть пустым.")
            return
        self.core.ask(self, "update", {"crew_description": text},
                      done=lambda _: self.crew_note.setText("Сохранено"),
                      failed=self.crew_note.setText)

    def _bot(self) -> QWidget:
        area, box = self._section("Куда присылать заказы",
                                  "Заказы приходят от бота в выбранный чат.")
        step = self.steps["bot"] = BotStep(self.core)
        step.done.connect(self._step_done)
        step.hide()

        def other_chat() -> None:
            self._start_step("bot")
            step.token_box.hide()
            step.connect_bot(None)

        box.addLayout(row(button("Выбрать другой чат", "main", other_chat),
                          button("Подключить другого бота", "",
                                 lambda: self._start_step("bot")), None))
        box.addSpacing(10)
        box.addWidget(step)
        box.addStretch()
        return area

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
        area, box = self._section("Ключ и расходы")
        self.spent_text = label("", "text", wrap=True)
        box.addWidget(self.spent_text)
        box.addWidget(label("Точную сумму показывает сайт Anthropic.", "muted"))
        step = self.steps["key"] = KeyStep(self.core)
        step.done.connect(self._step_done)
        step.hide()
        box.addLayout(row(button("Заменить ключ", "", lambda: self._start_step("key")), None))
        box.addSpacing(10)
        box.addWidget(step)
        box.addStretch()
        return area

    def _missed(self) -> QWidget:
        area, box = self._section("Пропущенные сообщения")
        self.missed_on = ToggleRow(
            "Разбирать пропущенное",
            "Если компьютер был выключен, программа проверит то, что пришло без неё.")
        self.missed_on.changed.connect(lambda on: self._save(catch_up=on))
        box.addWidget(self.missed_on)
        self.missed_hours = QSpinBox(minimum=1, maximum=168, suffix=" ч")
        self.missed_hours.setFixedWidth(120)
        self._hours_timer = QTimer(self, singleShot=True, interval=600)
        self._hours_timer.timeout.connect(
            lambda: self._save(catch_up_hours=self.missed_hours.value()))
        self.missed_hours.valueChanged.connect(lambda _: self._hours_timer.start())
        box.addLayout(row(label("За сколько последних часов", "text"), self.missed_hours, None))
        box.addWidget(label("Заказы старше обычно уже кто-то забрал.", "muted"))
        box.addStretch()
        return area

    def _black(self) -> QWidget:
        area, box = self._section(
            "Чёрный список",
            "Сообщения этих людей программа не показывает. Сюда попадают те, "
            "у кого вы нажали «Реклама» под карточкой.")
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


def money(dollars: float) -> str:
    return f"${dollars:.2f}" if dollars >= 0.005 or dollars == 0 else "меньше $0.01"
