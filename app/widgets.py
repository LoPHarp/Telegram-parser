"""Small building blocks shared by the screens."""
import time

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from parser_core.i18n import LANGUAGES, language, plural, tr

from . import icons, motion, theme


def label(text: str = "", kind: str = "text", wrap: bool = False) -> QLabel:
    result = QLabel(text)
    result.setProperty("kind", kind)
    result.setTextFormat(Qt.PlainText)  # texts come from strangers
    result.setWordWrap(wrap)
    return result


class Lit(QPushButton):
    """Lights up as soon as the pointer is over it."""

    def initStyleOption(self, option) -> None:
        # Qt lights a button only after the second move of the mouse over it
        super().initStyleOption(option)
        if self.isEnabled() and self.underMouse():
            option.state |= QStyle.State_MouseOver


class Button(Lit):
    """The icon turns bronze under the pointer, together with the words."""

    WARM = ("link", "icon")  # the kinds without a background of their own

    def __init__(self, text: str, kind: str = "", icon: str = "", size: int = 20):
        super().__init__(text)
        self.setProperty("kind", kind)
        self.setCursor(Qt.PointingHandCursor)
        self._icon, self._size = icon, size
        self.setProperty("back", icon == "back")
        if icon:
            self.setIconSize(QSize(size, size))
            self._tint(theme.TEXT)

    def _tint(self, color: str) -> None:
        if self._icon:
            self.setIcon(icons.icon(self._icon, color, self._size))

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        if self.isEnabled() and self.property("kind") in self.WARM:
            self._tint(theme.BRONZE_HOVER)

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._tint(theme.TEXT)


def button(text: str, kind: str = "", on_click=None, icon: str = "") -> QPushButton:
    result = Button(text, kind, icon, 26 if kind == "big" else 20)
    if on_click:
        result.clicked.connect(lambda: on_click())
    return result


def restyle(widget: QWidget, kind: str = "") -> None:
    if kind:
        widget.setProperty("kind", kind)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def card(*children, spacing: int = 8, margins: tuple = (24, 20, 24, 20)) -> QFrame:
    frame = QFrame()
    frame.setObjectName("card")
    box = QVBoxLayout(frame)
    box.setContentsMargins(*margins)
    box.setSpacing(spacing)
    for child in children:
        box.addWidget(child)
    return frame


def row(*children, spacing: int = 12) -> QHBoxLayout:
    """Widgets in a line; None is a stretch."""
    line = QHBoxLayout()
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(spacing)
    for child in children:
        line.addStretch() if child is None else line.addWidget(child)
    return line


def clear(layout: QLayout) -> None:
    while item := layout.takeAt(0):
        if widget := item.widget():
            widget.hide()
            widget.deleteLater()
        elif inner := item.layout():
            clear(inner)


def scrolled(content: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


class SideBySide(QWidget):
    """A form with an example on its right; in a narrow window the example goes below the form."""

    def __init__(self, form: QWidget, side: QWidget, below: int = 0):
        """below: the left margin of the example when it is under the form."""
        super().__init__()
        self.form, self.side, self._below = form, side, below
        self._margins = side.layout().contentsMargins()
        content = QWidget()
        self._column = QVBoxLayout(content)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.addWidget(form)
        self._line = QHBoxLayout(self)
        self._line.setContentsMargins(0, 0, 0, 0)
        self._line.setSpacing(16)
        self._line.addWidget(scrolled(content), 3)
        self._line.addWidget(side, 2)
        self.wide = True
        content.installEventFilter(self)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.arrange()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.LayoutRequest:  # the form has got wider or narrower
            self.arrange()
        return super().eventFilter(watched, event)

    def arrange(self) -> None:
        both = self.width() - self._line.spacing()
        room = min(both * 3 // 5, both - self.side.minimumWidth())
        wide = room >= self.form.minimumSizeHint().width()
        if wide == self.wide:
            return
        self.wide = wide
        if wide:
            self.side.layout().setContentsMargins(self._margins)
            self.side.setMinimumHeight(0)
            self._line.addWidget(self.side, 2)
        else:
            self.side.layout().setContentsMargins(self._below, 6, 22, 24)
            self.side.setMinimumHeight(480)
            self._column.addWidget(self.side)
        self.side.show()


class Page(QWidget):
    """A screen: a title on top, content below."""

    def __init__(self, core, title: str = "", scroll: bool = True):
        super().__init__()
        self.core = core
        self.setObjectName("page")
        self.setAttribute(Qt.WA_StyledBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        self.box = QVBoxLayout(content)
        self.box.setContentsMargins(36, 34, 36, 30)
        self.box.setSpacing(18)
        if title:
            self.box.addWidget(label(title, "title"))
        outer.addWidget(scrolled(content) if scroll else content)

    def on_show(self) -> None:
        """Called every time the screen is opened."""

    def on_event(self, kind: str, data) -> None:
        """Something happened in the core."""


class Elided(QLabel):
    """Wrapped text of at most `lines` lines, with "…" at the end."""

    cut_changed = Signal(bool)

    def __init__(self, text: str, kind: str, lines: int):
        super().__init__()
        self.setProperty("kind", kind)
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._full, self._lines = " ".join(text.split()), lines
        self.cut = False
        self.setMinimumWidth(1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fit()

    def _fit(self) -> None:
        metrics, width = QFontMetrics(self.font()), max(self.width(), 40)
        limit = metrics.lineSpacing() * self._lines + 2

        def fits(text: str) -> bool:
            # two pixels less: the label itself wraps a little earlier than the measure
            box = metrics.boundingRect(QRect(0, 0, width - 2, 10000), int(Qt.TextWordWrap), text)
            return box.height() <= limit

        text, before = self._full, self.cut
        self.cut = not fits(text)
        if self.cut:
            low, high = 0, len(text)
            while low < high:  # the longest beginning that fits
                middle = (low + high + 1) // 2
                low, high = (middle, high) if fits(text[:middle] + "…") else (low, middle - 1)
            text = text[:low].rstrip() + "…"
        if text != self.text():
            self.setText(text)
        self.setFixedHeight(min(limit, metrics.boundingRect(
            QRect(0, 0, width - 2, 10000), int(Qt.TextWordWrap), text).height() + 2))
        if self.cut != before:
            self.cut_changed.emit(self.cut)


class NavButton(Lit):
    """A menu item; the chosen one has a bronze strip on the left."""

    def __init__(self, text: str, icon: str):
        super().__init__("   " + text)
        self._icon = icon
        self.setProperty("kind", "nav")
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setIconSize(QSize(28, 28))
        self.toggled.connect(self._color)
        self._color(False)

    def _color(self, on: bool) -> None:
        self.setIcon(icons.icon(self._icon, theme.BRONZE if on else theme.TEXT, 28))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.isChecked():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.BRONZE))
            painter.drawRoundedRect(0, 12, 5, self.height() - 24, 2, 2)


class Dot(QWidget):
    """A glowing status light."""

    def __init__(self, size: int = 64):
        super().__init__()
        self.setFixedSize(size, size)
        self._color = theme.FAINT

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        center, radius = QPoint(self.width() // 2, self.height() // 2), self.width() / 2
        glow = QRadialGradient(center, radius)
        color = QColor(self._color)
        for stop, alpha in ((0.0, 150), (0.5, 80), (1.0, 0)):
            color.setAlpha(alpha)
            glow.setColorAt(stop, color)
        painter.setBrush(glow)
        painter.drawEllipse(center, radius, radius)
        painter.setBrush(QColor(self._color))
        painter.drawEllipse(center, radius * 0.44, radius * 0.44)


class Toggle(QAbstractButton):
    """An on/off switch."""

    def __init__(self, on: bool = False, name: str = ""):
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(58, 32)
        self.setAccessibleName(name)
        self._place = 0.0
        self._animation = QPropertyAnimation(self, b"place", self)
        self._animation.setDuration(140)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._slide)
        self.set_quietly(on)

    def set_quietly(self, on: bool) -> None:
        """Without telling anybody: used to show the saved value."""
        self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(False)
        self._animation.stop()
        self._place = float(on)
        self.update()

    def _slide(self, on: bool) -> None:
        self._animation.stop()
        if not motion.enabled():
            self.set_quietly(on)
            return
        self._animation.setStartValue(self._place)
        self._animation.setEndValue(float(on))
        self._animation.start()

    def _get_place(self) -> float:
        return self._place

    def _set_place(self, value: float) -> None:
        self._place = value
        self.update()

    place = Property(float, _get_place, _set_place)

    def sizeHint(self) -> QSize:
        return QSize(58, 32)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        off, on = QColor("#4a4a50"), QColor(theme.BRONZE)
        mix = QColor.fromRgbF(*(a + (b - a) * self._place for a, b in
                                zip(off.getRgbF()[:3], on.getRgbF()[:3])))
        if not self.isEnabled():
            mix.setAlphaF(0.4)
        painter.setBrush(mix)
        painter.drawRoundedRect(self.rect(), 16, 16)
        painter.setBrush(QColor(theme.TEXT if self.isEnabled() else theme.FAINT))
        painter.drawEllipse(round(4 + 26 * self._place), 4, 24, 24)
        if self.hasFocus() or self.underMouse() and self.isEnabled():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QColor(theme.TEXT if self.hasFocus() else theme.BRONZE_HOVER))
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 15, 15)


class ToggleRow(QFrame):
    """A line of text with a switch on the right."""

    changed = Signal(bool)

    def __init__(self, title: str, hint: str = "", on: bool = False):
        super().__init__()
        self.setObjectName("card")
        line = QHBoxLayout(self)
        line.setContentsMargins(22, 14, 22, 14)
        line.setSpacing(18)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = label(title, "strong", wrap=True)
        texts.addWidget(self.title)
        if hint:
            texts.addWidget(label(hint, "muted", wrap=True))
        line.addLayout(texts, 1)
        self.toggle = Toggle(on, title)
        self.toggle.toggled.connect(self.changed.emit)
        line.addWidget(self.toggle)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        works = self.toggle.isEnabled()
        self.setCursor(Qt.PointingHandCursor if works else Qt.ArrowCursor)
        self.setProperty("hover", works)
        restyle(self)

    def mouseReleaseEvent(self, event) -> None:
        if self.toggle.isEnabled() and self.rect().contains(event.position().toPoint()):
            self.toggle.toggle()


class Clickable(QFrame):
    """A card that works as a button."""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self.setProperty("hover", True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


class LanguageButton(Button):
    """The language's short name; a click opens the list of languages."""

    chosen = Signal(str)

    def __init__(self):
        super().__init__(f" {language().upper()}", "link", "globe")
        self.setToolTip(tr("Язык программы"))
        self.setAccessibleName(tr("Язык программы"))
        self.list = QMenu(self)
        for code, name in LANGUAGES.items():
            action = self.list.addAction(name, lambda c=code: self.chosen.emit(c))
            action.setCheckable(True)
            action.setChecked(code == language())
        self.clicked.connect(
            lambda: self.list.popup(self.mapToGlobal(self.rect().bottomLeft())))


class Flow(QLayout):
    """Places items in lines, like words in a text."""

    def __init__(self, spacing: int = 8):
        super().__init__()
        self._items, self._gap = [], spacing

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        return QSize(max((i.sizeHint().width() for i in self._items), default=0), 0)

    def _place(self, rect: QRect, move: bool) -> int:
        lines, width = [[]], 0
        for item in self._items:
            if item.isEmpty():  # hidden
                continue
            size = item.sizeHint()
            if lines[-1] and width + size.width() > rect.width():
                lines.append([])
                width = 0
            lines[-1].append((item, size))
            width += size.width() + self._gap
        y = rect.y()
        for line in lines:
            x, height = rect.x(), max((size.height() for _, size in line), default=0)
            for item, size in line:
                if move:
                    middle = y + (height - size.height()) // 2
                    item.setGeometry(QRect(QPoint(x, middle), size))
                x += size.width() + self._gap
            y += height + self._gap
        return max(0, y - self._gap - rect.y())


def ago(moment: float, now: float | None = None) -> str:
    minutes = max(0, int(((now or time.time()) - moment) // 60))
    if minutes < 1:
        return tr("только что")
    if minutes < 60:
        return tr("{} {} назад", minutes, plural(minutes, 'минуту', 'минуты', 'минут'))
    hours = minutes // 60
    if hours < 24:
        return tr("{} {} назад", hours, plural(hours, 'час', 'часа', 'часов'))
    return time.strftime(tr("%d.%m в %H:%M"), time.localtime(moment))


def flow(*children, spacing: int = 12) -> Flow:
    """Like row(), but what does not fit goes to the next line."""
    line = Flow(spacing)
    for child in children:
        line.addWidget(child)
    return line


def spaced(number: int) -> str:
    return f"{number:,}".replace(",", " ")


class WheelGuard(QObject):
    """The mouse wheel scrolls the page, not a dropdown or a number the pointer passes over.

    Without it, scrolling a long form quietly changes «= да» to «= нет» and the like.
    A dropdown or a number field reacts to the wheel only after it was clicked.
    """

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Wheel and isinstance(watched, (QComboBox, QAbstractSpinBox)) \
                and not watched.hasFocus():
            area = watched.parent()
            while area is not None and not isinstance(area, QAbstractScrollArea):
                area = area.parent()
            if area is not None:
                QApplication.sendEvent(area.verticalScrollBar(), event)
            return True
        return False
