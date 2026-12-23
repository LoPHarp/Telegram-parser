"""Charts drawn by hand: stacked columns that answer to the pointer, and plain bars."""
import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from parser_core.i18n import tr

from . import motion, theme

# Told apart by color-blind people too. The three families of Claude have their own colors,
# the other models take the free ones as they appear and keep them.
MODEL_COLORS = {"haiku": "#3987e5", "sonnet": "#c98500", "opus": "#d55181"}
MORE_COLORS = ("#199e70", "#9085e9", "#d95926", "#008300", "#e66767")
NEUTRAL = "#8c8c92"
_given: dict[str, str] = {}


def model_color(model: str) -> str:
    if model not in _given:
        family = next((color for name, color in MODEL_COLORS.items()
                       if model.startswith(f"claude-{name}")), None)
        free = [c for c in (family, *MORE_COLORS) if c and c not in _given.values()]
        _given[model] = free[0] if free else NEUTRAL
    return _given[model]


def nice_ticks(top: float, whole: bool) -> list[float]:
    """Round values from zero up, three or four steps, the last one not below `top`."""
    if top <= 0:
        return [0, 1] if whole else [0, 0.01]
    size = 10 ** math.floor(math.log10(top / 4))
    step = next(size * n for n in (1, 2, 2.5, 5, 10) if size * n * 4 >= top * 0.999999)
    if whole:
        step = max(1, math.ceil(step))
    return [step * n for n in range(math.ceil(top / step - 1e-6) + 1)]


def _font(widget: QWidget, size: int, bold: bool = False) -> QFont:
    font = QFont(widget.font())
    font.setPixelSize(size)
    font.setBold(bold)
    return font


def _top_rounded(place: QRectF, radius: float) -> QPainterPath:
    r = min(radius, place.width() / 2, place.height())
    path = QPainterPath()
    path.moveTo(place.bottomLeft())
    path.lineTo(place.left(), place.top() + r)
    path.quadTo(place.topLeft(), place.topLeft() + QPointF(r, 0))
    path.lineTo(place.right() - r, place.top())
    path.quadTo(place.topRight(), place.topRight() + QPointF(0, r))
    path.lineTo(place.bottomRight())
    path.closeSubpath()
    return path


class Columns(QWidget):
    """Stacked columns. The whole band above a label answers to the pointer and the keys.

    A column is {"label", "title", "values": {series: number}, "lines": [(color, text)],
    "total": text}; `lines` and `total` are shown in the tip.
    """

    picked = Signal(int)
    left = Signal()  # Escape: one level up

    def __init__(self):
        super().__init__()
        self.columns: list[dict] = []
        self.series: list[tuple[str, str]] = []  # (key, color), from the bottom up
        self.format = str
        self.whole = True
        self.clickable = True
        self.empty_text = tr("За это время нейросети не вызывались")
        self.current = -1  # the column under the pointer or chosen with the keys
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(330)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._grown = 1.0
        self._growth = QVariantAnimation(self, duration=450, startValue=0.0, endValue=1.0)
        self._growth.setEasingCurve(QEasingCurve.OutCubic)
        self._growth.valueChanged.connect(self._grow)

    def sizeHint(self):
        return self.minimumSizeHint().expandedTo(self.minimumSize())

    def show_columns(self, columns: list[dict], series: list[tuple[str, str]], value_format,
                     whole: bool, clickable: bool, fresh: bool) -> None:
        """fresh: another picture, so the columns grow; otherwise the numbers just change."""
        if fresh or len(columns) != len(self.columns):
            self.current = -1
        self.columns, self.series = columns, series
        self.format, self.whole, self.clickable = value_format, whole, clickable
        if fresh and self.isVisible() and motion.enabled():
            self._growth.stop()
            self._growth.start()
        self._set_current(self.current)

    def total(self, index: int) -> float:
        return sum(self.columns[index]["values"].values())

    def _grow(self, value: float) -> None:
        self._grown = value
        self.update()

    # --- where things are ---

    def _ticks(self) -> list[float]:
        return nice_ticks(max((self.total(i) for i in range(len(self.columns))), default=0),
                          self.whole)

    def _plot(self) -> QRectF:
        metrics = QFontMetricsF(_font(self, 14))
        side = max(metrics.horizontalAdvance(self.format(t)) for t in self._ticks()) + 14
        return QRectF(side, 28, self.width() - side - 2, self.height() - 28 - 32)

    def index_at(self, x: float) -> int:
        plot = self._plot()
        if not self.columns or not plot.left() <= x < plot.right():
            return -1
        return min(int((x - plot.left()) / (plot.width() / len(self.columns))),
                   len(self.columns) - 1)

    def label_font(self) -> QFont:
        """The largest letters with which every label fits into its column's place."""
        slot = self._plot().width() / max(len(self.columns), 1)
        for size in range(16, 9, -1):
            font = _font(self, size)
            widest = max((QFontMetricsF(font).horizontalAdvance(c["label"])
                          for c in self.columns if not c.get("wide")), default=0)
            if widest + 5 <= slot:
                return font
        return _font(self, 10)

    # --- the pointer and the keys ---

    def _set_current(self, index: int) -> None:
        self.current = index
        hand = self.clickable and index >= 0 and self.total(index) > 0
        self.setCursor(Qt.PointingHandCursor if hand else Qt.ArrowCursor)
        if index >= 0:
            c = self.columns[index]
            self.setAccessibleDescription(
                "; ".join([c["title"], *(text for _, text in c["lines"]), c["total"]]))
        self.update()

    def mouseMoveEvent(self, event) -> None:
        index = self.index_at(event.position().x())
        if index != self.current:
            self._set_current(index)

    def leaveEvent(self, event) -> None:
        self._set_current(-1)

    def focusOutEvent(self, event) -> None:
        self._set_current(-1)
        super().focusOutEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._open(self.index_at(event.position().x()))

    def _open(self, index: int) -> None:
        if self.clickable and index >= 0 and self.total(index) > 0:
            self.picked.emit(index)

    def keyPressEvent(self, event) -> None:
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(event.key())
        if step and self.columns:
            start = self.current if self.current >= 0 else (-1 if step > 0 else 0)
            self._set_current((start + step) % len(self.columns))
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._open(self.current)
        elif event.key() == Qt.Key_Escape:
            self.left.emit()
        else:
            super().keyPressEvent(event)

    # --- drawing ---

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        plot, ticks = self._plot(), self._ticks()
        self._draw_grid(painter, plot, ticks)
        if not any(self.total(i) for i in range(len(self.columns))):
            painter.setFont(_font(self, 17))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(plot, Qt.AlignCenter, self.empty_text)
        if self.columns:
            self._draw_columns(painter, plot, ticks[-1])
            if self.current >= 0:
                self._draw_tip(painter, plot)
        painter.end()

    def _draw_grid(self, painter: QPainter, plot: QRectF, ticks: list[float]) -> None:
        painter.setFont(_font(self, 14))
        for tick in ticks:
            y = round(plot.bottom() - plot.height() * tick / ticks[-1]) + 0.5
            painter.setPen(QPen(QColor("#3c3c42" if tick == 0 else "#26262a"), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(theme.FAINT))
            painter.drawText(QRectF(0, y - 10, plot.left() - 10, 20),
                             Qt.AlignRight | Qt.AlignVCenter, self.format(tick))

    def _draw_columns(self, painter: QPainter, plot: QRectF, top: float) -> None:
        slot = plot.width() / len(self.columns)
        width = min(max(slot * 0.62, slot - 14), slot - 2, 44)
        highest = max(range(len(self.columns)), key=self.total)
        label_font = self.label_font()
        for index, column in enumerate(self.columns):
            left, chosen = plot.left() + index * slot, index == self.current
            if chosen:
                band = QPainterPath()
                band.addRoundedRect(QRectF(left, plot.top() - 6, slot, plot.height() + 36), 6, 6)
                painter.fillPath(band, QColor(255, 255, 255, 16))
            painter.setOpacity(1.0 if chosen or self.current < 0 else 0.55)
            y = plot.bottom()
            parts = [(key, color) for key, color in self.series if column["values"].get(key)]
            for number, (key, color) in enumerate(parts):
                height = plot.height() * column["values"][key] / top * self._grown
                last = number == len(parts) - 1
                gap = 0 if last or height <= 4 else 2  # the card's color between the parts
                place = QRectF(left + (slot - width) / 2, y - max(height, 2),
                               width, max(height, 2))
                place.setTop(place.top() + gap)
                fill = QColor(color).lighter(118) if chosen else QColor(color)
                if last:
                    painter.fillPath(_top_rounded(place, 4), fill)
                else:
                    painter.fillRect(place, fill)
                y -= height
            painter.setOpacity(1.0)
            if index == highest and self.total(index) and self.current < 0:
                painter.setFont(_font(self, 15, bold=True))
                painter.setPen(QColor(theme.TEXT))
                text = self.format(self.total(index))
                room = QFontMetricsF(painter.font()).horizontalAdvance(text) + 4
                painter.drawText(
                    _inside(QRectF(left + (slot - room) / 2, y - 24, room, 20), plot),
                    Qt.AlignCenter, text)
            painter.setFont(label_font)
            painter.setPen(QColor(theme.TEXT if chosen else theme.MUTED))
            room = QRectF(left - 30, plot.bottom() + 6, slot + 60, 22)
            painter.drawText(room, Qt.AlignCenter, column["label"])

    def _draw_tip(self, painter: QPainter, plot: QRectF) -> None:
        column = self.columns[self.current]
        strong, plain = _font(self, 15, bold=True), _font(self, 15)
        lines = [(None, column["title"], strong), *((c, t, plain) for c, t in column["lines"]),
                 (None, column["total"], strong)]
        width = max(QFontMetricsF(f).horizontalAdvance(t) + (20 if c else 0)
                    for c, t, f in lines) + 28
        height = len(lines) * 24 + 20
        slot = plot.width() / len(self.columns)
        middle = plot.left() + (self.current + 0.5) * slot
        x = middle + slot / 2 + 8
        if x + width > self.width() - 2:
            x = middle - slot / 2 - 8 - width
        box = QRectF(max(x, 2), plot.top() + 4, width, height)
        path = QPainterPath()
        path.addRoundedRect(box, 10, 10)
        painter.fillPath(path, QColor("#2b2b2f"))
        painter.setPen(QPen(QColor("#45454b"), 1))
        painter.drawPath(path)
        y = box.top() + 10
        for color, text, font in lines:
            x = box.left() + 14
            if color:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(QRectF(x, y + 7, 11, 11), 3, 3)
                painter.setBrush(Qt.NoBrush)
                x += 20
            painter.setFont(font)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(QRectF(x, y, box.right() - x, 24),
                             Qt.AlignLeft | Qt.AlignVCenter, text)
            y += 24


def _inside(place: QRectF, plot: QRectF) -> QRectF:
    if place.right() > plot.right():
        place.moveRight(plot.right())
    if place.left() < plot.left():
        place.moveLeft(plot.left())
    return place


class Rows(QWidget):
    """Horizontal bars: a name and a number above each one."""

    LINE = 58

    def __init__(self):
        super().__init__()
        self.rows: list[tuple[str, float, str, str]] = []  # name, value, its text, color
        self._grown = 1.0
        self._growth = None

    def show_rows(self, rows: list[tuple[str, float, str, str]], fresh: bool = False) -> None:
        self.rows = rows
        if fresh and self.isVisible() and motion.enabled():
            if self._growth:
                self._growth.stop()
            self._growth = motion.run(self, 600, self._grow, self._stopped)
        self.setFixedHeight(max(len(rows), 1) * self.LINE)
        self.setAccessibleDescription("; ".join(f"{name}: {text}" for name, _, text, _ in rows))
        self.update()

    def _grow(self, k: float) -> None:
        self._grown = k
        self.update()

    def _stopped(self) -> None:
        self._growth, self._grown = None, 1.0

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        top = max((value for _, value, _, _ in self.rows), default=0) or 1
        for number, (name, value, text, color) in enumerate(self.rows):
            y = number * self.LINE
            painter.setFont(_font(self, 16))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QRectF(0, y, self.width(), 26), Qt.AlignLeft | Qt.AlignVCenter, name)
            painter.setFont(_font(self, 16, bold=True))
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(QRectF(0, y, self.width(), 26), Qt.AlignRight | Qt.AlignVCenter, text)
            for width, fill in ((self.width(), "#232326"),
                                (max(self.width() * value / top * self._grown, 4) if value else 0,
                                 color)):
                path = QPainterPath()
                path.addRoundedRect(QRectF(0, y + 30, width, 14), 4, 4)
                painter.fillPath(path, QColor(fill))
        painter.end()


class Dot(QWidget):
    """A colored square beside a model's name."""

    def __init__(self, color: str):
        super().__init__()
        self.color = color
        self.setFixedSize(14, 14)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.color))
        painter.drawRoundedRect(QRectF(1, 1, 12, 12), 3, 3)
        painter.end()
