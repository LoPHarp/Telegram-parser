"""python -m app"""
import logging
import logging.handlers
import os
import socket
import sys
from pathlib import Path

from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from parser_core.account import LOCK_PORT
from parser_core.config import saved_language, update_config
from parser_core.i18n import language, set_language, tr
from parser_core.paths import NAME, data_dir, prepare

from . import icons, system, theme

log = logging.getLogger(__name__)


def set_up_log(folder: Path) -> None:
    handler = logging.handlers.RotatingFileHandler(
        folder / "app.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, handlers=[handler],
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    for name in ("httpx", "httpcore", "telethon", "anthropic"):
        logging.getLogger(name).setLevel(logging.ERROR)  # the bot's address holds its token
    sys.excepthook = lambda *error: log.critical("unexpected error", exc_info=error)


def wake_running_copy() -> bool:
    """True if the program is already running: its window is shown instead."""
    pipe = QLocalSocket()
    pipe.connectToServer(NAME)
    if not pipe.waitForConnected(500):
        return False
    pipe.write(b"show")
    pipe.waitForBytesWritten(500)
    return True


def take_lock() -> socket.socket | None:
    """The same lock as the terminal uses: one Telegram login must not run twice."""
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
        return lock
    except OSError:
        lock.close()
        return None


def main() -> int:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        os.environ.pop(name, None)  # only the key entered in the program is used
    system.own_taskbar_icon()
    app = QApplication(sys.argv)
    app.setApplicationName(NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(icons.app_icon())
    theme.apply(app)
    if wake_running_copy():
        return 0
    folder = data_dir()
    set_language(saved_language(folder / "config.json"))
    lock = take_lock()
    if lock is None:
        QMessageBox.warning(None, tr("Telegram парсер"), tr("Программа уже запущена в терминале. "
                                                        "Сначала остановите её там."))
        return 1

    frozen = getattr(sys, "frozen", False)
    prepare(folder, None if frozen else Path(__file__).resolve().parent.parent)
    set_up_log(folder)
    config = folder / "config.json"
    set_language(saved_language(config))
    if not config.exists():
        update_config(config, language=language())  # so the next start speaks the same

    from parser_core.engine import Engine

    from .core import Core
    from .window import Window

    core = Core(lambda emit: Engine(config, folder / "state.db", emit))
    window = Window(core, system.Autostart())
    window.add_tray()

    QLocalServer.removeServer(NAME)
    server = QLocalServer()
    server.newConnection.connect(lambda: (server.nextPendingConnection(), window.bring()))
    server.listen(NAME)

    def leave() -> None:
        app.setProperty("leaving", True)
        window.hide()
        if window.tray:
            window.tray.hide()
        core.stop()
        app.quit()

    window.quit.connect(leave)
    waker = system.quit_on_ctrl_c(leave)  # noqa: F841 (must stay alive)

    def shutting_down(manager) -> None:
        app.setProperty("leaving", True)  # otherwise the window would refuse to close
        core.stop()

    app.commitDataRequest.connect(shutting_down)  # Windows is shutting down
    core.start()
    if "--hidden" not in sys.argv or not window.tray:
        window.show()
    window.begin()
    code = app.exec()
    core.stop()
    lock.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
