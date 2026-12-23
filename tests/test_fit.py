"""Nothing is cut off or covered, on any screen, in any language, down to the smallest window."""
import re
import sys

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontInfo, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedLayout,
    QWidget,
)
from test_app import make, qt  # noqa: F401 (fixtures)

from app.demo import every_screen, wait
from app.widgets import Elided
from parser_core.i18n import set_language


@pytest.fixture(autouse=True)
def back_to_russian():
    yield
    set_language("ru")


def widest(widget, pieces) -> int:
    return max((widget.fontMetrics().horizontalAdvance(piece) for piece in pieces), default=0)


def cut_text(w: QWidget) -> str:
    """What does not fit into the widget, or an empty string."""
    if isinstance(w, QLabel) and w.text() and not isinstance(w, Elided):
        rich = w.textFormat() == Qt.RichText
        text, room = re.sub("<[^>]*>", " ", w.text()) if rich else w.text(), w.contentsRect()
        if w.wordWrap():
            cut = w.heightForWidth(w.width()) > w.height() + 2
            cut = cut or not rich and widest(w, text.split()) > room.width() + 1
        else:
            cut = not rich and widest(w, text.split("\n")) > room.width() + 1
        return text if cut else ""
    if isinstance(w, QPushButton) and w.text():
        return w.text() if w.sizeHint().width() > w.width() + 1 else ""
    if isinstance(w, QLineEdit) and not w.text():
        return w.placeholderText() if widest(w, [w.placeholderText()]) > w.width() - 30 else ""
    if isinstance(w, QComboBox):
        return w.currentText() if widest(w, [w.currentText()]) > w.width() - 50 else ""
    return ""


def misplaced(w: QWidget) -> list[str]:
    """Neighbours that cover one another or stick out."""
    if not w.layout() or isinstance(w.layout(), QStackedLayout):
        return []
    inside = [k for k in w.children() if isinstance(k, QWidget) and k.isVisible()
              and not k.isWindow() and w.layout().indexOf(k) >= 0]
    found = [f"{type(k).__name__} sticks out" for k in inside
             if not w.rect().adjusted(-1, -1, 1, 1).contains(k.geometry())]
    for number, one in enumerate(inside):
        for other in inside[number + 1:]:
            common = one.geometry() & other.geometry()
            if common.width() > 1 and common.height() > 1:
                found.append(f"{type(one).__name__} covers {type(other).__name__}")
    return found


def faults(window) -> list[str]:
    found = []
    for w in window.root.currentWidget().findChildren(QWidget):
        if not w.isVisible() or w.width() <= 1:
            continue
        if text := cut_text(w):
            found.append(f"cut: {text[:60]}")
        if isinstance(w, QScrollArea) and w.horizontalScrollBar().maximum() > 0:
            found.append(f"wider than the window by {w.horizontalScrollBar().maximum()}")
        found += misplaced(w)
    return found


@pytest.mark.parametrize("size", [(960, 600), (1180, 800)])
@pytest.mark.parametrize("code", ["en", "ru", "uk", "el"])
def test_everything_fits(make, code, size):  # noqa: F811
    if sys.platform == "win32" and QGuiApplication.platformName() == "offscreen":
        pytest.skip("without a screen Qt does not see the Windows fonts")
    set_language(code)
    window, engine = make()
    window.setFixedSize(*size)  # fixed: Windows does not stretch a window past a small screen
    found, seen = [], []

    def look(name: str) -> None:
        seen.append(name)
        for _ in range(8):  # a slow computer needs time to put everything in its place
            wait(250)
            wrong = faults(window)
            if not wrong:
                return
        found.extend(f"{name}: {fault}" for fault in wrong)

    every_screen(window, engine, look)
    assert len(seen) > 30
    assert (window.width(), window.height()) == size
    font = QFontInfo(QApplication.font())
    assert not found, "\n".join([f"{font.family()}, {font.pixelSize()} px", *found])
