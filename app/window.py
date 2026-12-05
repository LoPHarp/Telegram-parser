from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMenu,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import icons, system, theme
from .pages.chats import ChatsPage
from .pages.home import STATUSES, HomePage
from .pages.journal import JournalPage
from .pages.settings import SettingsPage
from .pages.words import WordsPage
from .widgets import NavButton, label
from .wizard import Wizard

NAME = "Telegram парсер"
VERSION = "1.0"


class Window(QWidget):
    quit = Signal()

    def __init__(self, core, autostart):
        super().__init__()
        self.core = core
        self.setObjectName("window")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle(NAME)
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(960, 600)
        self.status = "connecting"
        self.tray: QSystemTrayIcon | None = None
        self._told_about_tray = False
        self._awake = True

        self.home = HomePage(core)
        self.chats = ChatsPage(core)
        self.journal = JournalPage(core)
        self.words = WordsPage(core)
        self.settings = SettingsPage(core, autostart)
        self.pages = [("Главная", "home", self.home), ("Чаты", "chats", self.chats),
                      ("Журнал", "journal", self.journal), ("Слова", "words", self.words),
                      ("Настройки", "settings", self.settings)]
        self.stack = QStackedWidget()
        self.nav = QButtonGroup(self)
        self.main = QWidget()
        line = QHBoxLayout(self.main)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        line.addWidget(self._side())
        line.addWidget(self.stack, 1)

        self.wizard = Wizard(core, autostart)
        self.root = QStackedWidget()
        self.root.addWidget(self.main)
        self.root.addWidget(self.wizard)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.root)

        self.home.action.connect(self._action)
        self.home.open_orders.connect(self._open_orders)
        self.wizard.finished.connect(self._wizard_finished)
        self.settings.keep_awake.connect(self._set_awake)
        core.event.connect(self._event)
        self._fit_screen()

    def _side(self) -> QWidget:
        side = QWidget()
        side.setObjectName("side")
        side.setAttribute(Qt.WA_StyledBackground)
        side.setFixedWidth(250)
        box = QVBoxLayout(side)
        box.setContentsMargins(10, 28, 10, 18)
        box.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(10, 0, 0, 0)
        head.setSpacing(14)
        brand = QLabel()
        brand.setPixmap(icons.pixmap("brand", 38, theme.BRONZE))
        head.addWidget(brand)
        head.addWidget(label(NAME, "brand"))
        head.addStretch()
        box.addLayout(head)
        box.addSpacing(26)
        for number, (title, icon, page) in enumerate(self.pages):
            item = NavButton(title, icon)
            item.clicked.connect(lambda _=False, n=number: self.open(n))
            self.nav.addButton(item, number)
            box.addWidget(item)
            self.stack.addWidget(page)
        box.addStretch()
        version = label(f"Версия {VERSION}", "faint")
        version.setAlignment(Qt.AlignCenter)
        box.addWidget(version)
        return side

    def _fit_screen(self) -> None:
        free = self.screen().availableGeometry()
        self.resize(min(1180, int(free.width() * 0.94)), min(800, int(free.height() * 0.92)))
        self.move(free.center() - self.rect().center())

    # --- moving around ---

    def begin(self) -> None:
        """The wizard opens by itself only while something is not connected."""
        def decide(ready: dict) -> None:
            if all(ready.values()):
                self.open(0)
            else:
                self._open_wizard(ready)
                self.bring()

        self.core.ask(self, "setup_state", done=decide)
        self.core.ask(self, "settings", done=lambda data: self._set_awake(data["keep_awake"]))

    def open(self, number: int) -> None:
        self.root.setCurrentWidget(self.main)
        before, page = self.stack.currentWidget(), self.pages[number][2]
        if before is self.settings and page is not self.settings:
            self.settings.on_hide()
        self.nav.button(number).setChecked(True)
        self.stack.setCurrentWidget(page)
        page.on_show()

    def _open_orders(self) -> None:
        self.open(2)
        self.journal.open("orders")

    def _open_wizard(self, ready: dict) -> None:
        self.root.setCurrentWidget(self.wizard)
        self.wizard.begin(ready)

    def _wizard_finished(self) -> None:
        self.open(0)
        self.core.ask(self, "settings", done=lambda data: self._set_awake(data["keep_awake"]))

    def _action(self, name: str) -> None:
        if name in ("pause", "resume"):
            self.core.ask(self, "set_paused", name == "pause")
        elif name == "login":
            self.open(4)
            self.settings.open("account")
            self.settings._start_step("account")
        else:
            self.core.ask(self, "setup_state", done=self._finish_setup)

    def _finish_setup(self, ready: dict) -> None:
        if [name for name, ok in ready.items() if not ok] == ["chats"]:
            self.open(1)
        else:
            self._open_wizard(ready)

    def _event(self, kind: str, data) -> None:
        if kind == "status":
            self.core.ask(self, "home", done=self._show_status)
        if self.root.currentWidget() is self.wizard:
            self.wizard.on_event(kind, data)
        else:
            self.stack.currentWidget().on_event(kind, data)

    def _show_status(self, data: dict) -> None:
        self.status = data["status"]
        self._apply_awake()
        if not self.tray:
            return
        title, color, _, action = STATUSES[self.status]
        self.tray.setIcon(icons.app_icon(theme.YELLOW if data["problem"] else color))
        self.tray.setToolTip(f"{NAME}: {title.lower()}")
        self.pause_item.setText("Продолжить" if action == "resume" else "Пауза")
        self.pause_item.setEnabled(action in ("pause", "resume"))

    def _set_awake(self, on: bool) -> None:
        self._awake = on
        self._apply_awake()

    def _apply_awake(self) -> None:
        system.keep_awake(self._awake and self.status not in ("paused", "setup"))

    # --- the tray ---

    def add_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(icons.app_icon(theme.YELLOW), self)
        self.tray.setToolTip(NAME)
        menu = QMenu(self)
        menu.addAction("Открыть", self.bring)
        self.pause_item = menu.addAction("Пауза", lambda: self.core.ask(
            self, "set_paused", self.status != "paused"))
        menu.addSeparator()
        menu.addAction("Выйти", self.quit.emit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda why: why != QSystemTrayIcon.Context and self.bring())
        self.tray.messageClicked.connect(self.bring)
        self.tray.show()

    def bring(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        system.dark_title_bar(self)

    def closeEvent(self, event) -> None:
        if QApplication.instance().property("leaving"):
            event.accept()
            return
        event.ignore()
        if not self.tray:  # nowhere to hide: the cross means quit
            self.quit.emit()
            return
        self.hide()
        if not self._told_about_tray:
            self._told_about_tray = True
            self.tray.showMessage(NAME, "Программа продолжает работать. "
                                        "Открыть её можно здесь, у часов.", icons.app_icon())
