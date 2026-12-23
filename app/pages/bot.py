"""One scheme: its chats, filters, journal and settings, with a menu on the left."""
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parser_core.i18n import tr

from ..chat_list import ChatList
from ..setup_steps import BotStep
from ..widgets import NavButton, Page, ToggleRow, button, label, plural, restyle, row, spaced
from .blocks import BlocksPage
from .card import CardPage
from .filters import FiltersPage
from .journal import JournalPage


class ChatsPage(Page):
    def __init__(self, core):
        super().__init__(core, tr("Каналы"), scroll=False)
        self.bot_id = ""
        self.box.addWidget(label(tr("Включите чаты и каналы, которые слушает эта схема."), "muted"))
        self.list = ChatList(core)
        self.box.addWidget(self.list, 1)

    def on_show(self) -> None:
        self.list.bot_id = self.bot_id
        self.list.load()


class BotSettingsPage(Page):
    deleted = Signal()
    renamed = Signal(str)

    def __init__(self, core):
        super().__init__(core, tr("Настройки схемы"))
        self.bot_id = ""
        self.name = QLineEdit(placeholderText=tr("Название схемы"))
        self.name.setMaxLength(60)
        self.name.returnPressed.connect(self._rename)
        self.name_note = label("", "good")
        self.box.addWidget(label(tr("Название"), "strong"))
        self.box.addLayout(row(self.name, button(tr("Сохранить"), "", self._rename)))
        self.box.addWidget(self.name_note)

        self.active = ToggleRow(tr("Схема включена"), tr("Выключенная схема не получает сообщений "
                                                     "и не тратит деньги на нейросети."))
        self.active.changed.connect(lambda on: self._save(active=on))
        self.box.addWidget(self.active)

        self.box.addSpacing(8)
        self.box.addWidget(label(tr("Куда присылать заказы"), "section"))
        self.destination = label("", "text", wrap=True)
        self.box.addWidget(self.destination)
        self.step = BotStep(core)
        self.step.done.connect(self._connected)
        self.step.hide()
        self.connect_button = button(tr("Подключить бота"), "main", lambda: self.start_connecting())
        self.other_chat = button(tr("Выбрать другой чат"), "", self._other_chat)
        self.shared = QComboBox()
        self.shared.setAccessibleName(tr("Бот из другой схемы"))
        self.shared.setCursor(Qt.PointingHandCursor)
        self.shared.setMinimumWidth(280)
        self.shared.activated.connect(self._use_shared)
        self.box.addLayout(row(self.connect_button, self.shared, self.other_chat, None))
        self.shared_note = label("", "error", wrap=True)
        self.shared_note.hide()
        self.box.addWidget(self.shared_note)
        self.box.addWidget(self.step)

        self.box.addSpacing(8)
        self.box.addWidget(label(tr("Пропущенные сообщения"), "section"))
        self.missed = ToggleRow(
            tr("Разбирать пропущенное"),
            tr("Если компьютер был выключен, схема проверит то, что пришло без неё."))
        self.missed.changed.connect(self._missed_switched)
        self.box.addWidget(self.missed)
        self.hours = QSpinBox(minimum=1, maximum=168, suffix=tr(" ч"))
        self.hours.setFixedWidth(120)
        self._hours_timer = QTimer(self, singleShot=True, interval=600)
        self._hours_timer.timeout.connect(lambda: self._save(catch_up_hours=self.hours.value()))
        self.hours.valueChanged.connect(lambda _: self._hours_timer.start())
        self.box.addLayout(row(label(tr("За сколько последних часов"), "text"), self.hours, None))
        self.box.addWidget(label(tr("Заказы старше обычно уже кто-то забрал."), "muted"))

        self.box.addSpacing(8)
        self.box.addWidget(label(tr("Правки и дописанные сообщения"), "section"))
        self.watch = ToggleRow(
            tr("Следить за правками и удалениями"),
            tr("Если автор исправит заказ, карточка обновится. Если удалит, карточка получит "
               "красную пометку."))
        self.watch.changed.connect(lambda on: self._save(watch_changes=on))
        self.box.addWidget(self.watch)
        self.again = ToggleRow(
            tr("Проверять изменённые сообщения повторно"),
            tr("Выключено: нейросеть смотрит каждое сообщение один раз, правки попадают в карточку "
               "бесплатно. Включено: после каждой правки или дописанного сообщения нейросеть "
               "спрашивают заново, и каждый раз это стоит денег."))
        self.again.changed.connect(lambda on: self._save(recheck_changes=on))
        self.box.addWidget(self.again)
        self.minutes = QSpinBox(minimum=1, maximum=60, suffix=tr(" мин"))
        self.minutes.setFixedWidth(120)
        self.count = QSpinBox(minimum=1, maximum=20, suffix=tr(" сообщ."))
        self.count.setFixedWidth(120)
        self._more_bot = ""  # whose numbers wait to be saved: the page may show another by then
        self._more_timer = QTimer(self, singleShot=True, interval=600)
        self._more_timer.timeout.connect(self._save_more)
        for field in (self.minutes, self.count):
            field.valueChanged.connect(self._more_changed)
        self.box.addLayout(row(label(tr("Дописанное считать продолжением в течение"), "text"),
                               self.minutes, None))
        self.box.addLayout(row(label(tr("Сообщений автора в одной карточке не больше"), "text"),
                               self.count, None))
        self.box.addWidget(label(
            tr("Время идёт от первого сообщения автора. Ждать программа не будет: заказ приходит "
               "сразу, а дописанное добавляется в его карточку. Если сообщений больше, в конце "
               "карточки будет «…»."), "muted", wrap=True))

        self.box.addSpacing(8)
        self.box.addWidget(label(tr("Перепроверить сообщения"), "section"))
        self.box.addWidget(label(
            tr("Прогнать через эту схему сообщения из её чатов за последние дни. Пригодится, если "
               "поменяли нейросети или подключили к боту новых людей. Уже присланные карточки не "
               "повторятся."), "muted", wrap=True))
        self.days = QSpinBox(minimum=1, maximum=14, suffix=tr(" дн."))
        self.days.setValue(7)
        self.days.setFixedWidth(120)
        self.find_button = button(tr("Найти сообщения"), "", self._find)
        self.box.addLayout(
            row(label(tr("За последние"), "text"), self.days, self.find_button, None)
        )
        self.found = label("", "text", wrap=True)
        self.start = button(tr("Проверить"), "main", self._start)
        self.cancel = button(tr("Отмена"), "", self._cancel_found)
        self.stop = button(tr("Остановить"), "", lambda: self.core.ask(self, "recheck_stop"))
        self.box.addWidget(self.found)
        self.box.addLayout(row(self.start, self.cancel, self.stop, None))
        self._recheck_view("idle")

        self.box.addSpacing(18)
        self.delete = button(tr("Удалить схему"), "danger", self._ask_delete)
        self.sure = label(tr("Схема, её чаты и настройки пропадут. Журнал останется в файлах. "
                             "Сам бот Telegram не удалится."), "warn", wrap=True)
        self.yes = button(tr("Да, удалить"), "danger", self._delete)
        self.no = button(tr("Отмена"), "", self._keep)
        self.box.addLayout(row(self.delete, None))
        self.box.addWidget(self.sure)
        self.box.addLayout(row(self.yes, self.no, None))
        self.box.addStretch()
        self._keep()

    def on_show(self) -> None:
        self._keep()
        self.name_note.clear()
        self.refresh()

    def on_hide(self) -> None:
        if self.step.isVisible():
            self.step.on_hide()
            self.step.hide()

    def on_event(self, kind: str, data) -> None:
        if self.step.isVisible():
            self.step.on_event(kind, data)
        if kind == "recheck" and data["bot"] == self.bot_id:
            self._progress(data)

    def refresh(self) -> None:
        self.core.ask(self, "bot", self.bot_id, done=self.show_data)

    def show_data(self, data: dict) -> None:
        if not self.name.hasFocus():
            self.name.setText(data["name"])
        self.active.toggle.set_quietly(data["active"])
        self.destination.setText(tr("Сейчас: {}.", data['destination']) if data["has_bot"] else
                                 tr("Бот Telegram ещё не подключён: заказам некуда приходить."))
        restyle(self.destination, "text" if data["has_bot"] else "warn")
        self.connect_button.setText(
            tr("Подключить другого бота") if data["has_bot"] else tr("Подключить бота")
        )
        self.other_chat.setVisible(data["has_bot"])
        self.core.ask(self, "destinations", self.bot_id, done=self._show_shared)
        self.missed.toggle.set_quietly(data["catch_up"])
        if not self._hours_timer.isActive():  # a fresh change is not saved yet
            with QSignalBlocker(self.hours):
                self.hours.setValue(data["catch_up_hours"])
        self.hours.setEnabled(data["catch_up"])
        self.watch.toggle.set_quietly(data["watch_changes"])
        self.again.toggle.set_quietly(data["recheck_changes"])
        if not self._more_timer.isActive():
            with QSignalBlocker(self.minutes), QSignalBlocker(self.count):
                self.minutes.setValue(round(data["splice_max_seconds"] / 60))
                self.count.setValue(data["splice_max_messages"])

    def _save(self, **values) -> None:
        self.core.ask(self, "update_bot", self.bot_id, values, done=lambda _: self.refresh())

    def _more_changed(self) -> None:
        self._more_bot = self.bot_id
        self._more_timer.start()

    def _save_more(self) -> None:
        self.core.ask(self, "update_bot", self._more_bot, {
            "splice_max_seconds": self.minutes.value() * 60,
            "splice_max_messages": self.count.value()}, done=lambda _: self.refresh())

    def _missed_switched(self, on: bool) -> None:
        self.hours.setEnabled(on)
        self._save(catch_up=on)

    def _rename(self) -> None:
        name = " ".join(self.name.text().split())
        restyle(self.name_note, "good")
        self.core.ask(
            self,
            "update_bot",
            self.bot_id,
            {"name": name},
            done=lambda _: (self.name_note.setText(tr("Сохранено")), self.renamed.emit(name)),
            failed=lambda text: (restyle(self.name_note, "error"), self.name_note.setText(text)),
        )

    # --- checking the last days again ---

    def _recheck_view(self, state: str) -> None:
        """idle, finding, found, running."""
        self.find_button.setEnabled(state in ("idle", "found"))
        self.days.setEnabled(state in ("idle", "found"))
        self.found.setVisible(state != "idle" or bool(self.found.text()))
        self.start.setVisible(state == "found")
        self.cancel.setVisible(state == "found")
        self.stop.setVisible(state == "running")

    def _find(self) -> None:
        self._say_found(tr("Читаю чаты… В больших чатах это займёт минуту."), "muted")
        self._recheck_view("finding")
        self.core.ask(self, "recheck_find", self.bot_id, self.days.value(), done=self._show_found,
                      failed=lambda text: (self._say_found(text, "error"),
                                           self._recheck_view("idle")))

    def _show_found(self, data: dict) -> None:
        if not data["groups"]:
            self._say_found(tr("За {} дн. нет сообщений, которые схема ещё не присылала.",
                               data['days']), "text")
            self._recheck_view("idle")
            return
        words = (tr("Нашлось {} {} в {} {}. До нейросетей дойдут {}, остальные бесплатно отсеют "
                    "фильтры. ", spaced(data['messages']),
                    plural(data['messages'], 'сообщение', 'сообщения', 'сообщений'),
                    data['chats'], plural(data['chats'], 'чате', 'чатах', 'чатах'),
                    spaced(data['to_ai'])))
        if not data["to_ai"]:
            words += tr("Нейросети не понадобятся.")
        elif data["cost"] is None:
            words += tr("Сколько это будет стоить, неизвестно: у модели не указана цена.")
        else:
            words += tr("Это будет стоить не больше примерно {}.", money(data['cost']))
        self._say_found(words, "text")
        self._recheck_view("found")

    def _start(self) -> None:
        self._recheck_view("running")
        self._say_found(tr("Начинаю…"), "muted")
        self.core.ask(self, "recheck_start", self.bot_id,
                      failed=lambda text: (self._say_found(text, "error"),
                                           self._recheck_view("idle")))

    def _cancel_found(self) -> None:
        self.found.clear()
        self._recheck_view("idle")

    def _progress(self, data: dict) -> None:
        cards = f"{data['sent']} {plural(data['sent'], 'карточка', 'карточки', 'карточек')}"
        if not data["finished"]:
            self._recheck_view("running")
            self._say_found(tr("Проверено {} из {}, прислано {}.", data['done'], data['total'],
                               cards),
                            "text")
            return
        self._recheck_view("idle")
        if data["error"]:
            self._say_found(tr("{} Проверено {} из {}, прислано {}.", data['error'], data['done'],
                               data['total'], cards), "warn")
        else:
            self._say_found(tr("Готово: проверено {}, прислано {}.", data['done'], cards), "good")

    def _say_found(self, text: str, kind: str) -> None:
        restyle(self.found, kind)
        self.found.setText(text)
        self.found.show()

    # --- the Telegram bot ---

    def start_connecting(self) -> None:
        self.step.bot_id = self.bot_id
        self.step.show()
        self.step.on_show()
        self.step.token.setFocus()

    def _show_shared(self, places: list[dict]) -> None:
        """The bots of other schemes: the same bot can serve several schemes."""
        self.shared.clear()
        self.shared.addItem(tr("Бот из другой схемы  ▾"), "")
        for place in places:
            self.shared.addItem(place["text"], place["id"])
        self.shared.setVisible(bool(places))

    def _use_shared(self, index: int) -> None:
        source = self.shared.itemData(index)
        if not source:
            return
        self.shared_note.hide()
        self.core.ask(self, "use_destination", self.bot_id, source, done=lambda _: self.refresh(),
                      failed=lambda text: (self.shared_note.setText(text),
                                           self.shared_note.show()))

    def _other_chat(self) -> None:
        self.start_connecting()
        self.step.token_box.hide()
        self.step.connect_bot(None)

    def _connected(self) -> None:
        self.step.on_hide()
        self.step.hide()
        self.refresh()

    # --- deleting ---

    def _ask_delete(self) -> None:
        self.delete.hide()
        self.sure.show()
        self.yes.show()
        self.no.show()

    def _keep(self) -> None:
        self.delete.show()
        for part in (self.sure, self.yes, self.no):
            part.hide()

    def _delete(self) -> None:
        self.yes.setEnabled(False)
        self.core.ask(self, "delete_bot", self.bot_id,
                      done=lambda _: (self.yes.setEnabled(True), self.deleted.emit()),
                      failed=lambda text: (self.yes.setEnabled(True), self.sure.setText(text)))


class BotPage(QWidget):
    back = Signal()

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.bot_id = ""
        self.setObjectName("page")
        self.setAttribute(Qt.WA_StyledBackground)
        self.chats = ChatsPage(core)
        self.filters = FiltersPage(core)
        self.blocks = BlocksPage(core)
        self.card = CardPage(core)
        self.journal = JournalPage(core)
        self.settings = BotSettingsPage(core)
        self.sections = [
            (tr("Каналы"), "chats", self.chats),
            (tr("Фильтры"), "filter", self.filters),
            (tr("Нейросети"), "blocks", self.blocks),
            (tr("Карточка"), "card", self.card),
            (tr("Журнал"), "journal", self.journal),
            (tr("Настройки"), "settings", self.settings),
        ]
        for _, _, page in self.sections:  # the bot's name is the big title here
            page.box.setContentsMargins(32, 6, 36, 30)
            restyle(page.box.itemAt(0).widget(), "section")
        self.settings.deleted.connect(self.back.emit)
        self.settings.renamed.connect(lambda name: self.title.setText(name))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 0, 0)
        outer.setSpacing(4)
        outer.addLayout(row(button(tr(" Все схемы"), "link", self.back.emit, "back"), None))
        self.title = label("", "title")
        self.title.setContentsMargins(4, 0, 0, 8)
        outer.addWidget(self.title)
        body = QHBoxLayout()
        body.setSpacing(0)
        menu = QWidget()
        menu.setFixedWidth(230)
        items = QVBoxLayout(menu)
        items.setContentsMargins(0, 8, 0, 0)
        items.setSpacing(4)
        self.nav = QButtonGroup(self)
        self.stack = QStackedWidget()
        for number, (title, icon, page) in enumerate(self.sections):
            item = NavButton(title, icon)
            item.clicked.connect(lambda _=False, n=number: self.open(n))
            self.nav.addButton(item, number)
            items.addWidget(item)
            self.stack.addWidget(page)
        items.addStretch()
        body.addWidget(menu)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)

    def show_bot(self, bot_id: str, section: int = 0) -> None:
        self.bot_id = bot_id
        for _, _, page in self.sections:
            page.bot_id = bot_id
        self.title.setText("")
        self.core.ask(self, "bot", bot_id, done=lambda data: self.title.setText(data["name"]))
        self.open(section, force=True)

    def open(self, number: int, force: bool = False) -> None:
        page = self.sections[number][2]
        if not force and page is self.stack.currentWidget():
            if hasattr(page, "on_reselect"):  # e.g. from a block back to the list of blocks
                page.on_reselect()
            return
        self.leave()
        self.nav.button(number).setChecked(True)
        self.stack.setCurrentWidget(page)
        page.on_show()

    def leave(self) -> None:
        page = self.stack.currentWidget()
        if hasattr(page, "on_hide"):
            page.on_hide()

    def on_event(self, kind: str, data) -> None:
        self.stack.currentWidget().on_event(kind, data)


class NewBotPage(Page):
    created = Signal(str)
    back = Signal()

    def __init__(self, core):
        super().__init__(core)
        self.box.addLayout(row(button(tr(" Все схемы"), "link", self.back.emit, "back"), None))
        self.box.addWidget(label(tr("Новая схема"), "title"))
        self.box.addWidget(label(tr("Название видно только вам. Потом подключите бота Telegram "
                                    "(можно того же, что у другой схемы) и выберете чаты."),
                                 "muted", wrap=True))
        self.name = QLineEdit(placeholderText=tr("Например: Ремонт, крупные заказы"))
        self.name.setMaxLength(60)
        self.name.returnPressed.connect(self._create)
        self.box.addWidget(self.name)
        self.make = button(tr("Создать"), "main", self._create)
        self.box.addLayout(row(self.make, None))
        self.error = label("", "error", wrap=True)
        self.box.addWidget(self.error)
        self.box.addStretch()

    def on_show(self) -> None:
        self.name.clear()
        self.error.clear()
        self.make.setEnabled(True)
        self.name.setFocus()

    def _create(self) -> None:
        self.make.setEnabled(False)
        self.core.ask(self, "add_bot", self.name.text(), done=self.created.emit,
                      failed=lambda text: (self.make.setEnabled(True), self.error.setText(text)))


def money(dollars: float) -> str:
    return tr("меньше цента") if dollars < 0.01 else f"${dollars:.2f}"
