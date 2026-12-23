from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from parser_core.i18n import N_, language, tr

from . import icons, motion, system, theme
from .pages.bot import BotPage, NewBotPage
from .pages.cache import CachePage
from .pages.home import HomePage
from .pages.settings import SettingsPage
from .pages.stats import StatsPage
from .widgets import Dot, LanguageButton, button, label
from .wizard import Wizard

NAME = N_("Telegram парсер")
VERSION = "2.1"

# status: (text at the top, colour); {account} is the reading account's name
STATUSES = {
    "working": (N_("Подключено: {account}"), theme.GREEN),
    "idle": (N_("Ни одна схема не работает"), theme.FAINT),
    "connecting": (N_("Подключаюсь к Telegram…"), theme.YELLOW),
    "offline": (N_("Нет связи с Telegram"), theme.RED),
    "login_lost": (N_("Вход в Telegram слетел: войдите заново"), theme.RED),
    "setup": (N_("Настройка не закончена"), theme.YELLOW),
}


class Window(QWidget):
    quit = Signal()

    def __init__(self, core, autostart, keep_awake=system.keep_awake):
        super().__init__()
        self.core = core
        self._keep_awake = keep_awake
        self.setObjectName("window")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle(tr(NAME))
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(960, 600)
        self.status = "connecting"
        self.tray: QSystemTrayIcon | None = None
        self._told_about_tray = False
        self._awake = True
        self.autostart = autostart
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self._build()
        core.event.connect(self._event)
        self._fit_screen()

    def _build(self) -> None:
        """All the pages, in the chosen language."""
        core, autostart = self.core, self.autostart
        self.home = HomePage(core)
        self.new_bot = NewBotPage(core)
        self.bot = BotPage(core)
        self.settings = SettingsPage(core, autostart)
        self.stats = StatsPage(core)
        self.cache = CachePage(core)
        self.stack = QStackedWidget()
        for page in (self.home, self.new_bot, self.bot, self.settings, self.stats, self.cache):
            self.stack.addWidget(page)
        self.main = QWidget()
        column = QVBoxLayout(self.main)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._header())
        self.problem = label("", "warn", wrap=True)
        self.problem.setContentsMargins(36, 12, 36, 0)
        self.problem.hide()
        column.addWidget(self.problem)
        column.addWidget(self.stack, 1)

        self.wizard = Wizard(core, autostart)
        self.root = QStackedWidget()
        self.root.addWidget(self.main)
        self.root.addWidget(self.wizard)
        self.outer.addWidget(self.root)

        self.home.open_bot.connect(lambda bot_id: self.open_bot(bot_id))
        self.home.add_bot.connect(lambda: self._go(self.new_bot))
        self.new_bot.back.connect(self.open_home)
        self.new_bot.created.connect(self._bot_created)
        self.bot.back.connect(self.open_home)
        self.settings.back.connect(self.open_home)
        self.bot.blocks.open_keys.connect(self._open_key)
        self.stats.back.connect(self.open_home)
        self.stats.open_cache.connect(lambda: self._go(self.cache))
        self.cache.back.connect(lambda: self._go(self.stats))
        self.cache.open_prices.connect(lambda: self.open_settings("ai"))
        self.wizard.finished.connect(self._wizard_finished)
        self.settings.keep_awake.connect(self._set_awake)
        self.settings.animations.connect(self._set_animations)
        self.wizard.language.chosen.connect(self.choose_language)

    def _header(self) -> QWidget:
        header = QWidget()
        header.setObjectName("header")
        header.setAttribute(Qt.WA_StyledBackground)
        line = QHBoxLayout(header)
        line.setContentsMargins(20, 10, 14, 10)
        line.setSpacing(10)
        brand = QLabel()
        brand.setPixmap(icons.pixmap("brand", 30, theme.BRONZE))
        line.addWidget(brand)
        line.addWidget(label(tr(NAME), "brand"))
        line.addStretch()
        self.dot = Dot(26)
        self.state = button("", "link", self._state_clicked)
        self.state.setToolTip(tr("Состояние подключения"))
        self.language = LanguageButton()
        self.language.chosen.connect(self.choose_language)
        self.stats_button = button(" " + tr("Статистика"), "link", lambda: self._go(self.stats),
                                   "chart")
        self.stats_button.setToolTip(tr("Расходы, модели, вызовы по времени и кэш"))
        self.gear = button("", "icon", self.open_settings, "settings")
        self.gear.setIconSize(QSize(24, 24))
        self.gear.setToolTip(tr("Общие настройки"))
        self.gear.setAccessibleName(tr("Общие настройки"))
        line.addWidget(self.language)
        line.addSpacing(8)
        line.addWidget(self.stats_button)
        line.addSpacing(8)
        line.addWidget(self.dot)
        line.addWidget(self.state)
        line.addWidget(self.gear)
        return header

    def _fit_screen(self) -> None:
        free = self.screen().availableGeometry()
        self.resize(min(1180, int(free.width() * 0.94)), min(800, int(free.height() * 0.92)))
        self.move(free.center() - self.rect().center())

    # --- moving around ---

    def begin(self) -> None:
        """The wizard opens by itself only while something is not connected."""
        def decide(ready: dict) -> None:
            if all(ready.values()):
                self.open_home()
            else:
                self._open_wizard(ready)
                self.bring()

        self.core.ask(self, "setup_state", done=decide)
        self.core.ask(self, "settings", done=self._apply_settings)
        self._refresh_status()

    def _apply_settings(self, data: dict) -> None:
        self._set_awake(data["keep_awake"])
        self._set_animations(data["animations"])

    def _set_animations(self, on: bool) -> None:
        motion.set_enabled(on)
        self.home.backdrop.wake()

    def changeEvent(self, event) -> None:
        """Minimized or behind other windows: the background stands still."""
        super().changeEvent(event)
        if event.type() in (QEvent.ActivationChange, QEvent.WindowStateChange):
            self.home.backdrop.wake()

    def _go(self, page: QWidget) -> None:
        self.root.setCurrentWidget(self.main)
        if page is not self.settings or self.stack.currentWidget() is not self.settings:
            self._leave()
        motion.turn_page(self.stack, page)
        if page is not self.bot:  # the bot's page waits to be told which bot
            page.on_show()

    def _leave(self) -> None:
        """The page being closed saves what was typed and stops what it was doing."""
        page = self.stack.currentWidget()
        if page is self.settings:
            self.settings.on_hide()
        elif page is self.bot:
            self.bot.leave()

    def choose_language(self, code: str) -> None:
        if code != language():
            self._leave()
            self.core.ask(self, "set_language", code, done=lambda _: self._rebuild())

    def _rebuild(self) -> None:
        """The same place in the new language: the old pages are thrown away."""
        in_wizard = self.root.currentWidget() is self.wizard
        pages = ("home", "new_bot", "bot", "settings", "stats", "cache")
        place = next(name for name in pages if self.stack.currentWidget() is getattr(self, name))
        bot_id, section = self.bot.bot_id, self.bot.nav.checkedId()
        old = self.root
        self.outer.removeWidget(old)
        old.hide()
        old.deleteLater()
        self._build()
        self.setWindowTitle(tr(NAME))
        self._fill_tray()
        if in_wizard:
            self.root.setCurrentWidget(self.wizard)
            self.core.ask(self, "setup_state", done=self._open_wizard)
        elif place == "bot":
            self.open_bot(bot_id, max(0, section))
        else:
            self._go(getattr(self, place))
        self._refresh_status()

    def open_home(self) -> None:
        self._go(self.home)

    def open_bot(self, bot_id: str, section: int = 0) -> None:
        self._go(self.bot)
        self.bot.show_bot(bot_id, section)

    def open_settings(self, section: str = "") -> None:
        self._go(self.settings)
        if section:
            self.settings.open(section)

    def _open_key(self, company: str) -> None:
        self.open_settings("key")
        self.settings.open_key(company)

    def _bot_created(self, bot_id: str) -> None:
        """A new scheme goes straight to connecting its Telegram bot."""
        self.open_bot(bot_id, 5)
        self.bot.settings.start_connecting()

    def _state_clicked(self) -> None:
        if self.status == "login_lost":
            self.open_settings("account")
            self.settings._start_step("account")
        elif self.status == "setup":
            self.core.ask(self, "setup_state", done=self._open_wizard)
        else:
            self.open_settings()

    def _open_wizard(self, ready: dict) -> None:
        self.root.setCurrentWidget(self.wizard)
        self.wizard.begin(ready)

    def _wizard_finished(self) -> None:
        self.open_home()
        self.core.ask(self, "settings", done=lambda data: self._set_awake(data["keep_awake"]))

    def _event(self, kind: str, data) -> None:
        if kind in ("status", "bots"):
            self._refresh_status()
        if self.root.currentWidget() is self.wizard:
            self.wizard.on_event(kind, data)
        else:
            self.stack.currentWidget().on_event(kind, data)

    def _refresh_status(self) -> None:
        self.core.ask(self, "home", done=self._show_status)

    def _show_status(self, data: dict) -> None:
        self.status = data["status"]
        text, color = STATUSES[self.status]
        text = tr(text).format(account=data["account"] or tr("аккаунт Telegram"))
        self.state.setText(QFontMetrics(self.state.font()).elidedText(text, Qt.ElideRight, 360))
        self.dot.set_color(theme.YELLOW if data["problem"] and color == theme.GREEN else color)
        self.problem.setText(data["problem"])
        self.problem.setVisible(bool(data["problem"]))
        self._apply_awake()
        if self.tray:
            self.tray.setIcon(icons.app_icon(theme.YELLOW if data["problem"] else color))
            self.tray.setToolTip(f"{tr(NAME)}: {text.lower()}")

    def _set_awake(self, on: bool) -> None:
        self._awake = on
        self._apply_awake()

    def _apply_awake(self) -> None:
        wanted = self._awake and self.status not in ("idle", "setup")
        self.settings.show_awake(self._keep_awake(wanted) or not wanted)

    # --- the tray ---

    def add_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(icons.app_icon(theme.YELLOW), self)
        self.tray_menu = QMenu(self)
        self.tray.setContextMenu(self.tray_menu)
        self._fill_tray()
        self.tray.activated.connect(
            lambda why: why != QSystemTrayIcon.Context and self.bring())
        self.tray.messageClicked.connect(self.bring)
        self.tray.show()

    def _fill_tray(self) -> None:
        if self.tray:
            self.tray.setToolTip(tr(NAME))
            self.tray_menu.clear()
            self.tray_menu.addAction(tr("Открыть"), self.bring)
            self.tray_menu.addSeparator()
            self.tray_menu.addAction(tr("Выйти"), self.quit.emit)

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
            self.tray.showMessage(tr(NAME), tr("Программа продолжает работать. "
                                           "Открыть её можно здесь, у часов."), icons.app_icon())
