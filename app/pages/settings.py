"""General settings, the same for all bots: behind the gear at the top."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parser_core.i18n import N_, tr
from parser_core.providers import COMPANIES

from .. import icons, theme
from ..setup_steps import KeyStep, LoginStep
from ..widgets import (
    Clickable,
    Page,
    ToggleRow,
    button,
    card,
    clear,
    label,
    plural,
    restyle,
    row,
    scrolled,
)

NO_AWAKE = N_("Компьютер не принял эту просьбу и может уснуть. Выключите сон в его настройках "
              "питания.")
SECTIONS = ("account", "key", "ai", "black", "computer")


class SettingsPage(Page):
    keep_awake = Signal(bool)
    animations = Signal(bool)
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
        box.addLayout(row(button(tr(" Все схемы"), "link", self.back.emit, "back"), None))
        box.addWidget(label(tr("Общие настройки"), "title"))
        box.addWidget(label(tr("Они одинаковые для всех схем."), "muted"))
        box.addSpacing(8)
        for name, title in (("account", tr("Аккаунт Telegram")), ("key", tr("Ключи нейросетей")),
                            ("ai", tr("Цены нейросетей")),
                            ("black", tr("Чёрный список")), ("computer", tr("Компьютер"))):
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
        box.addLayout(row(button(tr(" Общие настройки"), "link", self.close_section, "back"), None))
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
        elif name == "key":
            self._say_key("")
            self._close_key()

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
                ("account", data["account"] or tr("Не подключён")),
                ("key", ", ".join(data["keys"]) or tr("Нет ключа")),
                ("black", f"{number} {plural(number, 'человек', 'человека', 'человек')}"
                 if number else tr("Пусто"))):
            self.values[name].setText(text)
        self.account_name.setText(data["account"] or tr("Аккаунт подключён"))
        self.awake.toggle.set_quietly(data["keep_awake"])
        self.moving.toggle.set_quietly(data["animations"])
        self.auto.toggle.set_quietly(self.autostart.enabled())
        self.auto.toggle.setEnabled(self.autostart.supported)
        self._show_black(data["blacklist"])

    def _save(self, **values) -> None:
        self.core.ask(self, "update", values, done=lambda _: self.refresh())

    # --- sections ---

    def _account(self) -> QWidget:
        area, box = self._section(
            tr("Аккаунт Telegram"),
            tr("С него программа читает чаты. Писать от его имени она не умеет."),
        )
        self.account_name = label("", "strong")
        box.addWidget(self.account_name)
        step = self.steps["account"] = LoginStep(self.core)
        step.done.connect(self._step_done)
        step.hide()
        box.addLayout(row(button(tr("Войти заново"), "main",
                                 lambda: self._start_step("account")), None))
        box.addSpacing(10)
        box.addWidget(step)
        box.addStretch()
        return area

    def _key(self) -> QWidget:
        area, box = self._section(
            tr("Ключи нейросетей"),
            tr("По ключу программа обращается к моделям компании, деньги списываются с вашего "
               "счёта у неё. Добавьте одну компанию или несколько: у каждого блока схемы может "
               "быть своя модель. Ключи лежат в хранилище паролей этого компьютера."))
        self.key_note = label("", "good", wrap=True)
        self.key_note.hide()
        box.addWidget(self.key_note)
        self.key_list = QWidget()
        self.key_lines = QVBoxLayout(self.key_list)
        self.key_lines.setContentsMargins(0, 0, 0, 0)
        self.key_lines.setSpacing(10)
        box.addWidget(self.key_list)
        self.key_form = QWidget()
        inside = QVBoxLayout(self.key_form)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(14)
        self.key_title = label("", "section")
        inside.addWidget(self.key_title)
        step = self.steps["key"] = KeyStep(self.core, choice=False)
        step.done.connect(self._key_saved)
        step.hide()
        inside.addWidget(step)
        inside.addLayout(row(button(tr("Отмена"), "small", self._close_key), None))
        self.key_form.hide()
        box.addWidget(self.key_form)
        box.addStretch()
        return area

    def _show_keys(self, companies: list[dict]) -> None:
        clear(self.key_lines)
        for c in companies:
            state = tr("Ключ сохранён") if c["has_key"] else tr("Ключа нет")
            if c["has_key"] and c["used"]:
                state += " · " + tr("нужен схемам: {}", ", ".join(c["used"]))
            head = QHBoxLayout()
            head.setSpacing(10)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(label(c["name"], "strong"))
            texts.addWidget(label(state, "good" if c["has_key"] else "faint", wrap=True))
            head.addLayout(texts, 1)
            if c["has_key"] and not c["used"]:
                head.addWidget(button(tr("Убрать"), "small",
                                      lambda i=c["id"], n=c["name"]: self._drop_key(i, n)),
                               0, Qt.AlignTop)
            head.addWidget(button(tr("Заменить") if c["has_key"] else tr("Добавить"), "small",
                                  lambda i=c["id"]: self.open_key(i)), 0, Qt.AlignTop)
            holder = QWidget()
            holder.setLayout(head)
            head.setContentsMargins(0, 0, 0, 0)
            self.key_lines.addWidget(card(holder, label(c["note"], "muted", wrap=True)))

    def open_key(self, company: str) -> None:
        """The form for one company's key, in place of the list."""
        self._say_key("")
        self.key_title.setText(COMPANIES[company].name)
        self.steps["key"].set_company(company)
        self.key_list.hide()
        self.key_form.show()
        self._start_step("key")

    def _close_key(self) -> None:
        self._leave_step()
        self.key_form.hide()
        self.key_list.show()
        self.core.ask(self, "companies", done=self._show_keys)
        self.refresh()

    def _key_saved(self) -> None:
        name = self.steps["key"].company.name
        self._close_key()
        self._say_key(tr("Ключ {} сохранён. Его модели можно выбрать в блоках схем.", name))

    def _say_key(self, text: str, kind: str = "good") -> None:
        restyle(self.key_note, kind)
        self.key_note.setText(text)
        self.key_note.setVisible(bool(text))

    def _drop_key(self, company: str, name: str) -> None:
        def done(_) -> None:
            self._close_key()
            self._say_key(tr("Ключ {} убран.", name))

        self.core.ask(self, "delete_key", company, done=done,
                      failed=lambda text: self._say_key(text, "error"))

    def _ai(self) -> QWidget:
        area, box = self._section(
            tr("Цены нейросетей"),
            tr("По этим ценам программа считает расходы в статистике и советует, нужен ли кэш. "
               "Они в долларах за миллион токенов. Здесь модели, которые работают в схемах; если "
               "компания поменяет цену, её можно исправить."))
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
            self.price_grid.addWidget(label(prices["name"], "strong", wrap=True), line, 0)
            edits = {}
            for column, key in enumerate(names, 1):
                if key.startswith("write") and not prices["claude"]:
                    continue  # nothing is written into the cache by our word there
                edit = QLineEdit(f"{prices[key]:g}" if key in prices else "")
                edit.setMaximumWidth(110)
                edits[key] = edit
                self.price_grid.addWidget(edit, line, column)
            self.price_grid.addWidget(button(
                tr("Сохранить"), "small", lambda m=model, e=edits, n=prices["name"]:
                self._save_prices(m, n, {k: w.text() for k, w in e.items()})),
                line, len(names) + 1)

    def _save_prices(self, model: str, name: str, values: dict) -> None:
        def saved(_) -> None:
            restyle_note("good", tr("Цены {} сохранены.", name))

        def failed(text: str) -> None:
            restyle_note("error", text)

        def restyle_note(kind: str, text: str) -> None:
            restyle(self.price_note, kind)
            self.price_note.setText(text)

        self.core.ask(self, "set_prices", model, values, done=saved, failed=failed)

    def _black(self) -> QWidget:
        area, box = self._section(
            tr("Чёрный список"),
            tr("Сообщения этих людей не получает ни одна схема. Сюда попадают те, "
               "у кого нажали «Реклама» под карточкой любой схемы."))
        self.black_list = QVBoxLayout()
        self.black_list.setSpacing(8)
        box.addLayout(self.black_list)
        box.addStretch()
        return area

    def _show_black(self, people: list[tuple[str, str]]) -> None:
        clear(self.black_list)
        if not people:
            self.black_list.addWidget(label(tr("Пока никого."), "text"))
        for author_id, name in people:
            line = Clickable()
            line.setProperty("hover", False)
            line.setCursor(Qt.ArrowCursor)
            line.setFocusPolicy(Qt.NoFocus)
            inside = QHBoxLayout(line)
            inside.setContentsMargins(22, 12, 14, 12)
            inside.addWidget(label(name, "text"))
            inside.addStretch()
            inside.addWidget(button(tr("Убрать"), "small", lambda a=author_id: self.core.ask(
                self, "unblock", a, done=lambda _: self.refresh())))
            self.black_list.addWidget(line)

    def _computer(self) -> QWidget:
        area, box = self._section(tr("Компьютер"))
        self.auto = ToggleRow(tr("Запускать вместе с Windows"),
                              "" if self.autostart.supported else
                              tr("Работает в установленной программе на Windows."))
        self.auto.changed.connect(self.autostart.set)
        self.awake = ToggleRow(tr("Не давать компьютеру засыпать"),
                               tr("Пока компьютер спит, заказы не приходят."))
        self.awake.changed.connect(self._set_awake)
        box.addWidget(self.auto)
        self.moving = ToggleRow(tr("Анимации"),
                                tr("Живой фон на главной и плавные переходы. Выключите, если "
                                   "компьютер слабый."))
        self.moving.changed.connect(self._set_animations)
        box.addWidget(self.awake)
        self.awake_note = label(tr(NO_AWAKE), "warn", wrap=True)
        self.awake_note.hide()
        box.addWidget(self.awake_note)
        box.addWidget(self.moving)
        box.addStretch()
        return area

    def _set_awake(self, on: bool) -> None:
        self.keep_awake.emit(on)
        self._save(keep_awake=on)

    def show_awake(self, held: bool) -> None:
        """held: False if the computer was asked not to fall asleep and did not agree."""
        self.awake_note.setVisible(not held)

    def _set_animations(self, on: bool) -> None:
        self.animations.emit(on)
        self._save(animations=on)

