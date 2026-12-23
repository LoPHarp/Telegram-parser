"""Connecting Telegram, the bot and the key: used by the wizard and the settings."""
import qrcode
from PySide6.QtCore import QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from parser_core.i18n import N_, tr
from parser_core.providers import COMPANIES

from .widgets import Flow, button, label, restyle, row


def field(placeholder: str, secret: bool = False) -> QLineEdit:
    result = QLineEdit(placeholderText=placeholder)
    if secret:
        result.setEchoMode(QLineEdit.Password)
    return result


def open_link(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


class Step(QWidget):
    done = Signal()
    title = N_("")
    text = N_("")

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(14)
        self.error = label("", "error", wrap=True)
        self.build()
        self.box.addWidget(self.error)
        self.box.addStretch()

    def build(self) -> None: ...

    def on_show(self) -> None:
        self.error.clear()

    def on_hide(self) -> None: ...

    def on_event(self, kind: str, data) -> None: ...


class ApiStep(Step):
    title = N_("Данные для Telegram")
    text = N_("Их выдаёт сам Telegram, один раз. Откройте сайт, войдите по номеру телефона, "
              "нажмите «API development tools» и скопируйте сюда два значения.")

    def build(self) -> None:
        self.number = field("api_id", secret=True)
        self.hash = field("api_hash", secret=True)
        self.hash.returnPressed.connect(self.save)
        self.box.addLayout(row(button(tr("Открыть my.telegram.org"), "", lambda: open_link(
            "https://my.telegram.org/apps")), None))
        self.box.addWidget(self.number)
        self.box.addWidget(self.hash)
        self.box.addLayout(row(button(tr("Дальше"), "main", self.save), None))

    def save(self) -> None:
        self.core.ask(self, "set_api", self.number.text(), self.hash.text(),
                      done=self._saved, failed=self.error.setText)

    def _saved(self, _) -> None:
        self.number.clear()
        self.hash.clear()
        self.done.emit()


class QrCode(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("qr")
        self.setFixedSize(280, 280)
        self._matrix = []

    def show_url(self, url: str) -> None:
        code = qrcode.QRCode(border=0)
        code.add_data(url)
        self._matrix = code.get_matrix()
        self.update()

    def hide_code(self) -> None:
        self._matrix = []
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._matrix:
            return
        painter = QPainter(self)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("black"))
        margin = 18
        cell = (self.width() - 2 * margin) / len(self._matrix)
        for y, line in enumerate(self._matrix):
            for x, dark in enumerate(line):
                if dark:
                    painter.drawRect(QRectF(margin + x * cell, margin + y * cell,
                                            cell + 0.3, cell + 0.3))


class LoginStep(Step):
    title = N_("Вход в Telegram")
    text = N_("Программа только читает чаты этого аккаунта. Она ничего не пишет от его имени.")

    def build(self) -> None:
        self.qr = QrCode()
        guide = QVBoxLayout()
        guide.setSpacing(10)
        for text in (tr("1. Откройте Telegram на телефоне"),
                     tr("2. Настройки → Устройства → Подключить устройство"),
                     tr("3. Наведите камеру на этот код")):
            guide.addWidget(label(text, "text", wrap=True))
        self.wait = label(tr("Код обновляется сам."), "muted", wrap=True)
        guide.addSpacing(8)
        guide.addWidget(self.wait)
        guide.addStretch()
        self.code_box = QWidget()
        line = QHBoxLayout(self.code_box)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(28)
        line.addWidget(self.qr)
        line.addLayout(guide, 1)
        self.box.addWidget(self.code_box)

        self.password_box = QWidget()
        inside = QVBoxLayout(self.password_box)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(12)
        inside.addWidget(
            label(tr("У аккаунта есть облачный пароль. Введите его."), "text", wrap=True)
        )
        self.password = field(tr("Пароль"), secret=True)
        self.password.returnPressed.connect(self._send)
        inside.addWidget(self.password)
        self.enter = button(tr("Войти"), "main", self._send)
        inside.addLayout(row(self.enter, None))
        self.box.addWidget(self.password_box)
        self.again = button(tr("Попробовать ещё раз"), "main", self.on_show)
        self.box.addLayout(row(self.again, None))
        self._view("code")

    def _view(self, name: str) -> None:
        self.code_box.setVisible(name == "code")
        self.password_box.setVisible(name == "password")
        self.again.setVisible(name == "failed")

    def on_show(self) -> None:
        self.error.clear()
        self.qr.hide_code()
        self.wait.setText(tr("Готовлю код…"))
        self._view("code")
        self.core.ask(self, "start_login", failed=self._failed)

    def on_hide(self) -> None:
        self.qr.hide_code()
        self.password.clear()
        self.core.ask(self, "cancel_setup")

    def _failed(self, text: str) -> None:
        self.error.setText(text)
        self._view("failed")

    def _send(self) -> None:
        if self.password.text():
            self.enter.setEnabled(False)
            self.error.clear()
            self.core.ask(self, "send_password", self.password.text())
            self.password.clear()

    def on_event(self, kind: str, data) -> None:
        if kind == "qr":
            self.qr.show_url(data)
            self.wait.setText(tr("Код обновляется сам."))
        elif kind == "password":
            self._view("password")
            self.enter.setEnabled(True)
            self.error.setText(tr("Пароль не подошёл, попробуйте ещё раз.") if data else "")
            self.password.setFocus()
        elif kind == "login_failed":
            self._failed(data)
        elif kind == "login_done":
            self.done.emit()


class BotStep(Step):
    title = N_("Куда присылать заказы")
    text = N_("Заказы присылает бот Telegram. Создайте его у @BotFather командой /newbot "
              "и скопируйте сюда токен, который он пришлёт.")
    bot_id = ""  # which of our bots is being connected

    def build(self) -> None:
        self.token_box = QWidget()
        inside = QVBoxLayout(self.token_box)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(14)
        inside.addLayout(row(button(tr("Открыть BotFather"), "", lambda: open_link(
            "https://t.me/BotFather")), None))
        self.token = field(tr("Токен бота"), secret=True)
        self.token.returnPressed.connect(self._check)
        inside.addWidget(self.token)
        self.next = button(tr("Дальше"), "main", self._check)
        inside.addLayout(row(self.next, None))
        self.box.addWidget(self.token_box)

        self.wait_box = QWidget()
        waiting = QVBoxLayout(self.wait_box)
        waiting.setContentsMargins(0, 0, 0, 0)
        waiting.setSpacing(14)
        self.guide = label("", "text", wrap=True)
        waiting.addWidget(self.guide)
        self.open_button = button(tr("Открыть бота"), "main", lambda: open_link(
            f"https://t.me/{self._username}"))
        waiting.addLayout(row(self.open_button, None))
        self.found = label("", "strong", wrap=True)
        waiting.addWidget(self.found)
        self.yes = button(tr("Да, слать сюда"), "main", self._choose)
        self.no = button(tr("Нет, в другой чат"), "", self._other)
        waiting.addLayout(row(self.yes, self.no, None))
        self.box.addWidget(self.wait_box)
        self._username, self._chat, self._refused = "", None, set()
        self._start_view()

    def _start_view(self) -> None:
        self.token_box.show()
        self.wait_box.hide()
        self.next.setEnabled(True)

    def on_show(self) -> None:
        super().on_show()
        self._start_view()

    def on_hide(self) -> None:
        self.token.clear()
        self.core.ask(self, "cancel_setup")

    def _check(self) -> None:
        self.connect_bot(self.token.text())

    def connect_bot(self, token: str | None) -> None:
        """None: the bot that is already connected."""
        self.error.clear()
        self.next.setEnabled(False)
        self.core.ask(self, "check_bot", self.bot_id, token, done=self._checked,
                      failed=self._failed)

    def _failed(self, text: str) -> None:
        self.next.setEnabled(True)
        self.yes.setEnabled(True)
        self.error.setText(text)

    def _checked(self, username: str) -> None:
        self.token.clear()
        self._username, self._refused = username, set()
        self.guide.setText(
            tr("Бот найден: @{}. Откройте его и нажмите «Старт». Если заказы нужны в общей "
               "группе, добавьте бота в неё и напишите ему там (в группе с темами: в нужной "
               "теме), например «@{} привет».", username, username))
        self.token_box.hide()
        self.wait_box.show()
        self._other()

    def _other(self) -> None:
        if self._chat:
            self._refused.add(self._chat)
        self._chat = None
        self.open_button.show()
        self.found.setText(tr("Жду сообщение боту…"))
        restyle(self.found, "muted")
        self.yes.hide()
        self.no.hide()

    def on_event(self, kind: str, data) -> None:
        place = (data[0], data[2]) if kind == "bot_chat" else None
        if kind == "bot_chat" and not self._chat and place not in self._refused:
            self._chat = place
            self.open_button.hide()
            where = tr("«{}», тема «{}»", data[1], data[3]) if data[2] else f"«{data[1]}»"
            self.found.setText(tr("Боту написали из {}. Слать заказы сюда?", where))
            restyle(self.found, "strong")
            self.yes.setEnabled(True)
            self.yes.show()
            self.no.show()

    def _choose(self) -> None:
        self.yes.setEnabled(False)
        chat_id, thread = self._chat
        self.core.ask(self, "choose_bot_chat", chat_id, thread, done=lambda _: self.done.emit(),
                      failed=self._failed)


class KeyStep(Step):
    """A key of one company. In the wizard the user first says which one."""

    title = N_("Ключ нейросети")
    text = N_("Нейросеть читает смысл сообщений и отличает заказы от болтовни. Выберите "
              "компанию: ключ создаётся на её сайте, там же пополняется счёт. Ключи других "
              "компаний можно добавить потом.")

    def __init__(self, core, choice: bool = True):
        self.choice = choice
        self.company = COMPANIES["anthropic"]
        super().__init__(core)
        self.set_company("anthropic")

    def build(self) -> None:
        self.chips = {}
        if self.choice:
            line = Flow()
            for company in COMPANIES.values():
                chip = button(company.name, "chip", lambda c=company.id: self.set_company(c))
                chip.setCheckable(True)
                self.chips[company.id] = chip
                line.addWidget(chip)
            self.box.addLayout(line)
        self.about = label("", "muted", wrap=True)
        self.box.addWidget(self.about)
        self.site = button("", "", lambda: open_link(self.company.site))
        self.box.addLayout(row(self.site, None))
        self.key = field(tr("Ключ"), secret=True)
        self.key.returnPressed.connect(self.save)
        self.box.addWidget(self.key)
        self.next = button(tr("Проверить и сохранить"), "main", self.save)
        self.box.addLayout(row(self.next, None))

    def set_company(self, company: str) -> None:
        self.company = COMPANIES[company]
        for name, chip in self.chips.items():
            chip.setChecked(name == company)
        self.about.setText(tr(self.company.note))
        self.site.setText(tr("Открыть сайт {}", self.company.name))
        self.key.clear()
        self.error.clear()

    def save(self) -> None:
        if not self.key.text().strip():
            return
        self.error.clear()
        self.next.setEnabled(False)
        self.core.ask(self, "set_key", self.key.text(), self.company.id, done=self._saved,
                      failed=self._failed)

    def _saved(self, _) -> None:
        self.key.clear()
        self.next.setEnabled(True)
        self.done.emit()

    def _failed(self, text: str) -> None:
        self.next.setEnabled(True)
        self.error.setText(text)

    def on_hide(self) -> None:
        self.key.clear()
