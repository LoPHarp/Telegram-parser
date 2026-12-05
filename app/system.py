"""Windows-only conveniences. Elsewhere they do nothing, so the app runs on any computer."""
import ctypes
import signal
import sys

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


def keep_awake(on: bool) -> None:
    """Call from the window's thread: Windows forgets the request when its thread ends."""
    if WINDOWS:
        ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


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
