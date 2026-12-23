"""What differs from one system to another. Mostly Windows-only conveniences."""
import ctypes
import signal
import sys
import time

from parser_core.paths import NAME

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WINDOWS = sys.platform == "win32"
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


class Autostart:
    """The HKCU Run registry value. Works only for the built program."""

    supported = WINDOWS and getattr(sys, "frozen", False)

    def enabled(self) -> bool:
        if not self.supported:
            return False
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, NAME)
                return True
        except FileNotFoundError:
            return False

    def set(self, on: bool) -> None:
        if not self.supported:
            return
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if on:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{sys.executable}" --hidden')
            else:
                try:
                    winreg.DeleteValue(key, NAME)
                except FileNotFoundError:
                    pass


def keep_awake(on: bool) -> bool:
    """Whether the computer agreed. Call from the window's thread: Windows forgets the request
    when its thread ends."""
    if WINDOWS:
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)))
    if sys.platform.startswith("linux"):
        return desktop_awake.set(on)
    return not on


class DesktopAwake:
    """Linux: asks the desktop. KDE and Xfce know the first service, GNOME the second."""

    SERVICES = (("org.freedesktop.PowerManagement.Inhibit",
                 "/org/freedesktop/PowerManagement/Inhibit"),
                ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver"))
    CONNECTION = "telegram-parser-awake"
    PAUSE = 60  # seconds before a desktop that did not agree is asked again

    def __init__(self):
        self.held = False
        self._tried = -self.PAUSE

    def set(self, on: bool) -> bool:
        if on and not self.held and time.monotonic() - self._tried >= self.PAUSE:
            self._tried = time.monotonic()
            self.held = self._ask()
        elif not on:
            if self.held:
                self._leave()
            self.held, self._tried = False, -self.PAUSE
        return self.held == on

    def _ask(self) -> bool:
        from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage

        # a connection of its own: the desktop drops the request as soon as it is closed,
        # also if the program is killed
        bus = QDBusConnection.connectToBus(QDBusConnection.SessionBus, self.CONNECTION)
        for service, path in self.SERVICES if bus.isConnected() else ():
            desktop = QDBusInterface(service, path, service, bus)
            desktop.setTimeout(3000)
            if desktop.isValid() and desktop.call(
                    "Inhibit", NAME, "Reading Telegram chats").type() == QDBusMessage.ReplyMessage:
                return True
        self._leave()
        return False

    def _leave(self) -> None:
        from PySide6.QtDBus import QDBusConnection

        QDBusConnection.disconnectFromBus(self.CONNECTION)


desktop_awake = DesktopAwake()


def dark_title_bar(window) -> None:
    if WINDOWS:
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # 19 on older Windows 10
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(int(window.winId())), attribute, ctypes.byref(value),
                    ctypes.sizeof(value)) == 0:
                break


def own_taskbar_icon() -> None:
    if WINDOWS:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(NAME)


def quit_on_ctrl_c(leave):
    """Ctrl+C in the terminal closes the program properly.

    Qt keeps Python asleep, so a timer wakes it now and then to notice the key.
    Keep the returned timer alive.
    """
    from PySide6.QtCore import QTimer

    signal.signal(signal.SIGINT, lambda *_: leave())
    timer = QTimer()
    timer.timeout.connect(lambda: None)
    timer.start(300)
    return timer
