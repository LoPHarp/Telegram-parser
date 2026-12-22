"""General settings, the same for all bots: behind the gear at the top."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import icons, theme
from ..setup_steps import KeyStep, LoginStep
from ..widgets import Clickable, Page, ToggleRow, button, clear, label, plural, row, scrolled

SECTIONS = ("account", "key", "ai", "black", "computer")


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
                            ("ai", "Цены нейросетей и правки"),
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
        if name == "ai":
            self.price_note.clear()
            self.core.ask(self, "prices", done=self._show_prices)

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
                ("ai", "Слежу за правками" if data["watch_changes"] else "Правки не слежу"),
                ("black", f"{number} {plural(number, 'человек', 'человека', 'человек')}"
                 if number else "Пусто")):
            self.values[name].setText(text)
        self.account_name.setText(data["account"] or "Аккаунт подключён")
        self.awake.toggle.set_quietly(data["keep_awake"])
        self.watch.toggle.set_quietly(data["watch_changes"])
        for field, timer, value in (
                (self.window_minutes, self._window_timer, round(data["splice_max_seconds"] / 60)),
                (self.max_messages, self._messages_timer, data["splice_max_messages"])):
            if not timer.isActive():  # not while a new number is being typed
                field.blockSignals(True)
                field.setValue(value)
                field.blockSignals(False)
        self.recheck.toggle.set_quietly(data["recheck_changes"])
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

    def _ai(self) -> QWidget:
        area, box = self._section(
            "Цены нейросетей и правки",
            "По этим ценам программа считает расходы в статистике и советует, нужен ли кэш. "
            "Цены в долларах за миллион токенов; если Anthropic их поменяет, исправьте здесь.")
        self.watch = ToggleRow(
            "Следить за правками и удалениями",
            "Если автор исправит заказ, карточка обновится. Если удалит, карточка получит "
            "красную пометку. Переключатель срабатывает при следующем подключении к Telegram.")
        self.watch.changed.connect(lambda on: self._save(watch_changes=on))
        box.addWidget(self.watch)
        self.recheck = ToggleRow(
            "Проверять изменённые сообщения повторно",
            "Выключено: нейросеть смотрит каждое сообщение один раз, правки попадают в карточку "
            "бесплатно. Включено: после каждой правки или дописанного сообщения нейросеть "
            "спрашивают заново, и каждый раз это стоит денег.")
        self.recheck.changed.connect(lambda on: self._save(recheck_changes=on))
        box.addWidget(self.recheck)
        self.window_minutes = QSpinBox(minimum=1, maximum=60, suffix=" мин")
        self.window_minutes.setFixedWidth(120)
        self._window_timer = QTimer(self, singleShot=True, interval=600)
        self._window_timer.timeout.connect(
            lambda: self._save(splice_max_seconds=self.window_minutes.value() * 60))
        self.window_minutes.valueChanged.connect(lambda _: self._window_timer.start())
        box.addLayout(row(label("Дописанное считать продолжением заказа в течение", "text"),
                          self.window_minutes, None))
        self.max_messages = QSpinBox(minimum=1, maximum=20, suffix=" сообщ.")
        self.max_messages.setFixedWidth(120)
        self._messages_timer = QTimer(self, singleShot=True, interval=600)
        self._messages_timer.timeout.connect(
            lambda: self._save(splice_max_messages=self.max_messages.value()))
        self.max_messages.valueChanged.connect(lambda _: self._messages_timer.start())
        box.addLayout(row(label("Сообщений автора в одной карточке не больше", "text"),
                          self.max_messages, None))
        box.addWidget(label("Время идёт от первого сообщения автора. Ждать программа не будет: "
                            "заказ приходит сразу, а дописанное добавляется в его карточку. "
                            "Если сообщений больше, в конце карточки будет «…».",
                            "muted", wrap=True))
        box.addWidget(label("Цены", "section"))
        self.price_grid = QGridLayout()
        self.price_grid.setHorizontalSpacing(14)
        self.price_grid.setVerticalSpacing(8)
        box.addLayout(self.price_grid)
        self.price_note = label("", "good", wrap=True)
        box.addWidget(self.price_note)
        box.addStretch()
        return area

    def _show_prices(self, data: dict) -> None:
        clear(self.price_grid)
        names = data["names"]
        for column, title in enumerate(["", *names.values()]):
            self.price_grid.addWidget(label(title, "faint", wrap=True), 0, column)
        for line, (model, prices) in enumerate(data["models"].items(), 1):
            self.price_grid.addWidget(label(prices["name"], "strong"), line, 0)
            edits = {}
            for column, key in enumerate(names, 1):
                edit = QLineEdit(f"{prices[key]:g}")
                edit.setMaximumWidth(110)
                edits[key] = edit
                self.price_grid.addWidget(edit, line, column)
            self.price_grid.addWidget(button(
                "Сохранить", "small", lambda m=model, e=edits, n=prices["name"]:
                self._save_prices(m, n, {k: w.text() for k, w in e.items()})),
                line, len(names) + 1)

    def _save_prices(self, model: str, name: str, values: dict) -> None:
        def saved(_) -> None:
            restyle_note("good", f"Цены {name} сохранены.")

        def failed(text: str) -> None:
            restyle_note("error", text)

        def restyle_note(kind: str, text: str) -> None:
            self.price_note.setProperty("kind", kind)
            self.price_note.style().unpolish(self.price_note)
            self.price_note.style().polish(self.price_note)
            self.price_note.setText(text)

        self.core.ask(self, "set_prices", model, values, done=saved, failed=failed)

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

