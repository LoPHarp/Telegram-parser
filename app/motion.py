"""Quiet movement: messages drift behind the schemes, an order flies into its card.

Everything stands still while the window is hidden, minimized or behind other windows, and
nothing moves at all when animations are off in the general settings.
"""
import array
import math
import random
import time

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRect,
    QRectF,
    QSizeF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QRegion,
)
from PySide6.QtWidgets import QLabel, QStackedWidget, QWidget

from . import theme

DRIFT, FRAME = 50, 25  # milliseconds between two pictures: only drifting, something flies
FLIGHT = 1.9  # seconds a message flies
HALO = 26  # how far the light around a card reaches
MOST_FLIGHTS = 6  # at once; after a long pause messages come in hundreds
PALE = "#d8d8dc"
_enabled = True


def enabled() -> bool:
    return _enabled


def set_enabled(on: bool) -> None:
    global _enabled
    _enabled = bool(on)


def ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def tint(color: str, alpha: float) -> QColor:
    result = QColor(color)
    result.setAlphaF(max(0.0, min(1.0, alpha)))
    return result


def run(owner: QWidget, milliseconds: int, step, done=None) -> QVariantAnimation:
    """Calls step(0…1) while the time goes, then done()."""
    animation = QVariantAnimation(owner, duration=milliseconds, startValue=0.0, endValue=1.0)
    animation.setEasingCurve(QEasingCurve.OutCubic)
    animation.valueChanged.connect(step)
    if done:
        animation.finished.connect(done)
    animation.start(QVariantAnimation.DeleteWhenStopped)
    return animation


# --- the background of the main screen ---

def bubble(p: QPainter, spot: QPointF, width: float, lines: int, color: str, alpha: float,
           scale: float = 1.0, turn: float = 0.0) -> None:
    """A message without words: a rounded box, a tail and bars instead of the text."""
    height = 20 + 13 * lines
    p.save()
    p.translate(spot)
    p.rotate(turn)
    p.scale(scale, scale)
    box = QRectF(-width / 2, -height / 2, width, height)
    path = QPainterPath()
    path.addRoundedRect(box, 11, 11)
    tail = QPainterPath(QPointF(box.left() + 3, box.bottom() - 16))
    tail.lineTo(box.left() - 7, box.bottom())
    tail.lineTo(box.left() + 14, box.bottom())
    tail.closeSubpath()
    p.setBrush(tint(color, alpha * 0.32))
    p.setPen(QPen(tint(color, alpha), 1.3))
    p.drawPath(path.united(tail))
    p.setPen(Qt.NoPen)
    p.setBrush(tint(color, alpha * 1.15))
    for n in range(lines):
        long = (width - 26) * (0.55 if n == lines - 1 else 1.0)
        p.drawRoundedRect(QRectF(box.left() + 13, box.top() + 12 + 13 * n, long, 4.5), 2.2, 2.2)
    p.restore()


def _grain() -> QImage:
    """Noise weaker than one step of brightness: without it a dark gradient falls into rings."""
    size, rnd = 96, random.Random(5)
    dots = array.array("H")
    for _ in range(size * size):
        shade = rnd.randrange(257)  # out of 65535, white, so all four channels are equal
        dots.extend((shade, shade, shade, shade))
    return QImage(dots.tobytes(), size, size, size * 8, QImage.Format_RGBA64_Premultiplied).copy()


class Backdrop(QWidget):
    """Lies under the cards of a page. cards(): {bot id: widget}, in the page's order."""

    def __init__(self, page: QWidget, cards):
        super().__init__(page)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.cards = cards
        self.time = 0.0  # seconds the background has been moving
        self.flights: list[tuple[float, str, bool, float]] = []  # start, bot id, order, side
        self._last = 0.0
        self._painted = QRegion()
        self._glow = QPixmap()
        self._light, self._light_of = QPixmap(), None
        self._grain = _grain()
        self._random = random.Random()
        rnd = random.Random(11)
        self._drifting = [
            {"x": (n * 5 % 14 + 0.5) / 14 + rnd.uniform(-.03, .03), "phase": rnd.random(),
             "life": rnd.uniform(24, 38), "width": rnd.choice((74, 96, 120, 140)),
             "lines": rnd.choice((1, 2, 2, 3)), "sway": rnd.uniform(8, 20),
             "turn": rnd.uniform(-5, 5), "alpha": rnd.uniform(.10, .19)} for n in range(14)]
        self._timer = QTimer(self, interval=DRIFT)
        self._timer.timeout.connect(self._tick)
        self.lower()

    # --- when it moves ---

    def awake(self) -> bool:
        window = self.window()
        return enabled() and self.isVisible() and not window.isMinimized() and (
            window.isActiveWindow() or bool(self.flights))

    def wake(self) -> None:
        """Called when something may have changed; a sleeping background costs nothing."""
        if self.awake():
            if not self._timer.isActive():
                self._last = time.monotonic()
                self._timer.start()
        else:
            self._timer.stop()
        if not enabled():
            self.flights = []
        self.update()

    def _tick(self) -> None:
        now = time.monotonic()
        self.time += min(0.1, now - self._last)  # after a pause it goes on from the same place
        self._last = now
        self.flights = [f for f in self.flights if self.time < f[0] + FLIGHT + 2.5]
        if not self.awake():
            self._timer.stop()
            return
        self._timer.setInterval(FRAME if self.flights else DRIFT)
        self.move_cards()
        changed = self._painted.united(self._region())
        for card in self.cards().values():  # nothing can be seen through a card
            changed -= self.card_rect(card).toAlignedRect().adjusted(12, 12, -12, -12)
        self.update(changed)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.wake()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()
        self.flights = []
        self.move_cards()

    def fly(self, bot_id: str, order: bool) -> bool:
        """A message has arrived. False: nobody would see it fly."""
        window = self.window()
        if not enabled() or not self.isVisible() or window.isMinimized() \
                or bot_id not in self.cards():
            return False
        flying = sum(self.time < start + FLIGHT for start, *_ in self.flights)
        if flying >= MOST_FLIGHTS and not order:
            return False
        self.flights.append((self.time, bot_id, order, self._random.uniform(0.08, 0.92)))
        self.wake()
        return True

    # --- where things are ---

    def card_rect(self, card: QWidget) -> QRectF:
        return QRectF(QPointF(card.mapTo(self.parentWidget(), card.rect().topLeft())),
                      card.size())

    def flash(self, bot_id: str) -> float:
        """How brightly the card answers to an order that has just come in."""
        k = 0.0
        for start, target, order, _ in self.flights:
            since = self.time - start - FLIGHT
            if target == bot_id and order and since > -0.08:
                k = max(k, ease((since + 0.08) / 0.2) * (1 - ease((since - 0.35) / 1.5)))
        return k

    def move_cards(self) -> None:
        for bot_id, card in self.cards().items():
            card.set_glow(self.flash(bot_id))

    def _drifts(self):
        """(place, bubble, how visible, turn) of the messages that just drift by."""
        width, height, t = self.width(), self.height(), self.time
        line = max((self.card_rect(c).bottom() for c in self.cards().values()), default=0)
        for d in self._drifting:
            life = (t / d["life"] + d["phase"]) % 1
            y = height + 40 - life * (height + 40)
            seen = ease(life / 0.16) * (1 - ease((life - 0.72) / 0.28))
            seen *= ease((y - line + 70) / 110)  # nothing passes behind the words at the top
            if seen > 0.01:
                x = d["x"] * width + math.sin(t * 0.35 + d["phase"] * 9) * d["sway"]
                yield QPointF(x, y), d, seen, d["turn"] * math.cos(t * 0.3 + d["x"] * 7)

    def _path(self, bot_id: str, order: bool, side: float) -> QPainterPath | None:
        if not (card := self.cards().get(bot_id)):
            return None  # the scheme was deleted meanwhile
        rect = self.card_rect(card)
        begin = QPointF(side * self.width(), self.height() + 30)
        end = QPointF(rect.center().x(), rect.bottom() - 26)
        path = QPainterPath(begin)
        path.cubicTo(QPointF(begin.x(), begin.y() - 170), QPointF(end.x(), end.y() + 230), end)
        return path

    def _flying(self):
        for start, bot_id, order, side in self.flights:
            k = (self.time - start) / FLIGHT
            if 0 <= k < 1 and (path := self._path(bot_id, order, side)):
                yield path, k, ease(k) * 0.55 + k * 0.45, order, side

    def _region(self) -> QRegion:
        """Only what moves is painted again."""
        region = QRegion()
        for spot, d, _, _ in self._drifts():
            half = d["width"] // 2 + 20
            region += QRect(int(spot.x()) - half, int(spot.y()) - 46, 2 * half, 92)
        for path, _, at, order, _ in self._flying():
            for back in ((0, 0.06, 0.12, 0.18, 0.24, 0.3) if order else (0,)):
                spot = path.pointAtPercent(max(0.0, min(1.0, at - back)))
                region += QRect(int(spot.x()) - 90, int(spot.y()) - 70, 180, 140)
        for bot_id, card in self.cards().items():
            if self.flash(bot_id) or card.lift:
                region += self.card_rect(card).toAlignedRect().adjusted(-40, -40, 40, 44)
        return region

    # --- drawing ---

    def paintEvent(self, event) -> None:
        if not enabled():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, self._warmth())
        for spot, d, seen, turn in self._drifts():
            bubble(p, spot, d["width"], d["lines"], PALE, d["alpha"] * seen, turn=turn)
        for bot_id, card in self.cards().items():
            self._around(p, self.card_rect(card), card.lift, self.flash(bot_id))
        for flight in self._flying():
            self._draw_flight(p, *flight)
        self._painted = self._region()

    def _warmth(self) -> QPixmap:
        """The soft bronze light from below; drawn once for each size of the window."""
        ratio = self.devicePixelRatioF()
        size = self.size() * ratio
        if self._glow.size() != size:
            image = QImage(size, QImage.Format_RGBX64)
            image.setDevicePixelRatio(ratio)
            image.fill(QColor(theme.BG))
            light = QRadialGradient(self.width() * 0.5, self.height() * 1.12, self.width() * 0.62)
            light.setColorAt(0, tint(theme.BRONZE, 0.15))
            light.setColorAt(1, tint(theme.BRONZE, 0))
            p = QPainter(image)
            p.fillRect(self.rect(), light)
            p.fillRect(self.rect(), QBrush(self._grain))
            p.end()
            self._glow = QPixmap.fromImage(image.convertToFormat(QImage.Format_RGB32))
        return self._glow

    def _around(self, p: QPainter, rect: QRectF, lift: float, flash: float) -> None:
        p.setPen(Qt.NoPen)
        for n in range(12 if lift > 0 else 0):  # a soft shadow under a raised card
            e = 2 + n * 2.2
            p.setBrush(QColor(0, 0, 0, round(16 * lift)))
            p.drawRoundedRect(rect.adjusted(-e, -e + 9, e, e + 9), 12 + e, 12 + e)
        if flash > 0:
            p.setOpacity(flash)
            p.drawPixmap(rect.topLeft() - QPointF(HALO, HALO), self._halo(rect.size()))
            p.setOpacity(1)

    def _halo(self, card: QSizeF) -> QPixmap:
        """The light around a card. In 8 bits so many faint layers would turn green or red."""
        ratio = self.devicePixelRatioF()
        size = QSizeF(card.width() + 2 * HALO, card.height() + 2 * HALO)
        if self._light_of != (card, ratio):
            self._light_of = card, ratio
            image = QImage((size * ratio).toSize(), QImage.Format_RGBA64_Premultiplied)
            image.setDevicePixelRatio(ratio)
            image.fill(Qt.transparent)
            p = QPainter(image)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(tint(theme.BRONZE_HOVER, 0.034))
            for n in range(16):
                e = HALO - 1.6 * (n + 1)
                p.drawRoundedRect(QRectF(QPointF(0, 0), size).adjusted(e, e, -e, -e),
                                  12 + HALO - e, 12 + HALO - e)
            p.end()
            self._light = QPixmap.fromImage(image)
        return self._light

    @staticmethod
    def _draw_flight(p: QPainter, path: QPainterPath, k: float, at: float, order: bool,
                     side: float) -> None:
        for n in range(26 if order else 0):
            if (back := at - 0.011 * (n + 1)) > 0:
                size = 9 * (1 - n / 30)
                p.setPen(Qt.NoPen)
                p.setBrush(tint(theme.BRONZE_HOVER, 0.42 * (1 - n / 26) ** 1.6))
                p.drawEllipse(path.pointAtPercent(back), size, size)
        spot, turn = path.pointAtPercent(min(1.0, at)), 7 * math.sin(k * 5 + side * 6)
        shown, shrink = ease(k / 0.12), 0.25 * ease((k - 0.6) / 0.4)
        if order:
            bubble(p, spot, 118, 2, theme.BRONZE_HOVER, 0.95 * shown, 1.06 - shrink, turn)
        else:
            bubble(p, spot, 104, 2, PALE, 0.42 * shown, 1 - shrink, turn)


# --- numbers ---

class Number(QLabel):
    """A number whose changed digits roll up, like on a counter."""

    def __init__(self, text: str = "", kind: str = "count"):
        super().__init__(text)
        self.setProperty("kind", kind)
        self.setTextFormat(Qt.PlainText)
        self._before, self._k, self._warm = text, 1.0, False
        self._rolling: QVariantAnimation | None = None

    def roll(self, text: str, warm: bool = False) -> None:
        """warm: the number turns bronze for a moment."""
        if text == self.text():
            return
        self._before, self._warm = self.text(), warm
        self.setText(text)
        if self._rolling:
            self._rolling.stop()
        if not enabled() or not self.isVisible():
            self._k = 1.0
            return
        self._k = 0.0
        self._rolling = run(self, 1500 if warm else 420, self._step, self._rolled)

    def _step(self, k: float) -> None:
        self._k = k
        self.update()

    def _rolled(self) -> None:
        self._rolling, self._k = None, 1.0
        self.update()

    def paintEvent(self, event) -> None:
        if self._k >= 1:
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setFont(self.font())
        metrics = QFontMetricsF(self.font())
        heat = (1 - ease((self._k - 0.7) / 0.3)) if self._warm else 0.0
        cold, hot = QColor(theme.TEXT).getRgbF()[:3], QColor(theme.BRONZE_HOVER).getRgbF()[:3]
        p.setPen(QColor.fromRgbF(*(a + (b - a) * heat for a, b in zip(cold, hot))))
        k = ease(self._k / 0.6) if self._warm else self._k
        base = (self.height() + metrics.ascent() - metrics.descent()) / 2
        new = self.text()
        x, way = 0.0, self.height() * 0.8
        for old, digit in zip(self._before.rjust(len(new))[-len(new):], new):
            if old == digit:
                p.drawText(QPointF(x, base), digit)
            else:
                p.setOpacity(1 - k)
                p.drawText(QPointF(x, base - way * k), old)
                p.setOpacity(k)
                p.drawText(QPointF(x, base + way * (1 - k)), digit)
                p.setOpacity(1)
            x += metrics.horizontalAdvance(digit)


def count_up(target: QLabel, value: float, text) -> None:
    """The number runs from zero to its value; text(number) makes the words."""
    if old := getattr(target, "counting", None):
        old.stop()
    target.counting = None
    if not enabled() or not value or not target.isVisible():
        target.setText(text(value))
        return

    def done() -> None:
        target.counting = None
        target.setText(text(value))

    target.counting = run(target, 800, lambda k: target.setText(text(value * k)), done)


# --- pages ---

class _Fading(QWidget):
    """The picture of the page that was here before; it melts away."""

    def __init__(self, parent: QWidget, picture: QPixmap):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.picture, self.k = picture, 0.0
        self.setGeometry(parent.rect())

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setOpacity(1 - self.k)
        p.drawPixmap(0, 0, self.picture)


def turn_page(stack: QStackedWidget, page: QWidget) -> None:
    """Shows the page; the one before it melts away and the new one rises a little."""
    if old := getattr(stack, "turning", None):
        old.stop()
        old.finished.emit()
    before = stack.currentWidget()
    if before is page or not enabled() or not stack.isVisible() or stack.window().isMinimized():
        stack.setCurrentWidget(page)
        return
    fading = _Fading(stack, stack.grab())
    stack.setCurrentWidget(page)
    fading.show()
    fading.raise_()

    def step(k: float) -> None:
        fading.k = min(1.0, k * 1.25)
        fading.update()
        page.move(0, round(14 * (1 - k)))

    def done() -> None:
        if stack.turning:
            stack.turning = None
            page.move(0, 0)
            fading.hide()
            fading.deleteLater()

    stack.turning = run(stack, 260, step, done)
