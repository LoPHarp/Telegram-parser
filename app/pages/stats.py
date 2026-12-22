"""Statistics: each model's messages, tokens and money, calls by time, and what edits cost."""
import time
from datetime import datetime, timedelta

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from parser_core.stats import GAPS

from .. import theme
from ..widgets import Page, button, card, clear, label, restyle, row, spaced

PERIODS = (("today", "Сегодня"), ("week", "Неделя"), ("all", "Всё время"))
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря")


def money(value: float) -> str:
    return f"${value:.4f}" if value < 1 else f"${value:.2f}"


def tokens(value: int) -> str:
    return spaced(int(value))


class Bars(QWidget):
    """A bar chart; a click on a bar tells its number."""

    picked = Signal(int)

    def __init__(self):
        super().__init__()
        self.values: list[int] = []
        self.labels: list[str] = []
        self.clickable = True
        self.setMinimumHeight(190)
        self.setCursor(Qt.PointingHandCursor)

    def set_values(self, values: list[int], labels: list[str], clickable: bool) -> None:
        self.values, self.labels, self.clickable = values, labels, clickable
        self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
        self.update()

    def _bar(self, index: int) -> QRectF:
        width = self.width() / max(len(self.values), 1)
        return QRectF(index * width, 0, width, self.height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        top = max(self.values, default=0) or 1
        chart = self.height() - 22
        room = chart - 20  # the number above the tallest bar must fit
        for index, value in enumerate(self.values):
            place = self._bar(index)
            height = room * value / top
            bar = QRectF(place.left() + place.width() * 0.15, chart - height,
                         place.width() * 0.7, height)
            painter.fillRect(bar, QColor(theme.BRONZE if value else theme.LINE))
            if index < len(self.labels) and self.labels[index]:
                painter.setPen(QColor(theme.FAINT))
                painter.drawText(QRectF(place.left() - 10, chart + 2, place.width() + 20, 20),
                                 Qt.AlignHCenter, self.labels[index])
            if value and place.width() > 14:
                painter.setPen(QColor(theme.MUTED))
                painter.drawText(QRectF(place.left() - 10, max(chart - height - 18, 0),
                                        place.width() + 20, 18), Qt.AlignHCenter, str(value))
        painter.end()

    def mouseReleaseEvent(self, event) -> None:
        if self.clickable and self.values:
            index = int(event.position().x() // (self.width() / len(self.values)))
            if 0 <= index < len(self.values):
                self.picked.emit(index)


class Chart(QWidget):
    """Calls of one model: by hour of a day; a click on an hour shows its minutes."""

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.model = ""
        self.day = _today()
        self.hour: int | None = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.back = button("← Весь день", "small", self._whole_day)
        self.earlier = button("‹", "small", lambda: self._move(-1))
        self.later = button("›", "small", lambda: self._move(1))
        self.title = label("", "strong")
        box.addLayout(row(self.earlier, self.title, self.later, self.back, None))
        self.hint = label("Нажмите на час, чтобы увидеть его по минутам.", "faint")
        box.addWidget(self.hint)
        self.bars = Bars()
        self.bars.picked.connect(self._pick)
        box.addWidget(self.bars)

    def show_model(self, model: str) -> None:
        self.model = model
        self.refresh()

    def _move(self, days: int) -> None:
        self.day = int((datetime.fromtimestamp(self.day) + timedelta(days=days)).timestamp())
        self.hour = None
        self.refresh()

    def _whole_day(self) -> None:
        self.hour = None
        self.refresh()

    def _pick(self, index: int) -> None:
        if self.hour is None:
            self.hour = index
            self.refresh()

    def refresh(self) -> None:
        if not self.model:
            return
        d = datetime.fromtimestamp(self.day)
        when = f"{d.day} {MONTHS[d.month - 1]}"
        if self.hour is None:
            self.title.setText(f"Вызовы по часам, {when}")
            self.core.ask(self, "calls_chart", self.model, self.day, "day",
                          done=lambda v: self.bars.set_values(
                              v, [str(h) if h % 3 == 0 else "" for h in range(24)], True))
        else:
            start = int(datetime(d.year, d.month, d.day, self.hour).timestamp())
            self.title.setText(f"Вызовы по минутам, {when}, {self.hour}:00–{self.hour + 1}:00")
            self.core.ask(self, "calls_chart", self.model, start, "hour",
                          done=lambda v: self.bars.set_values(
                              v, [f":{m:02d}" if m % 10 == 0 else "" for m in range(60)], False))
        self.back.setVisible(self.hour is not None)
        self.hint.setVisible(self.hour is None)
        self.later.setEnabled(self.day < _today())


def _today() -> int:
    d = datetime.now()
    return int(datetime(d.year, d.month, d.day).timestamp())


class StatsPage(Page):
    back = Signal()
    open_cache = Signal()

    def __init__(self, core):
        super().__init__(core)
        self.period = "week"
        self.box.addLayout(row(button(" Все схемы", "link", self.back.emit, "back"), None))
        top = QHBoxLayout()
        top.addWidget(label("Статистика", "title"))
        top.addStretch()
        top.addWidget(button("Нужен ли кэш?", "main", self.open_cache.emit), 0, Qt.AlignVCenter)
        self.box.addLayout(top)
        self.period_buttons = {}
        line = QHBoxLayout()
        line.setSpacing(8)
        for key, name in PERIODS:
            self.period_buttons[key] = button(name, "small", lambda k=key: self._set_period(k))
            line.addWidget(self.period_buttons[key])
        line.addStretch()
        self.box.addLayout(line)
        self.summary = label("", "muted", wrap=True)
        self.box.addWidget(self.summary)
        self.models = QGridLayout()
        self.models.setHorizontalSpacing(18)
        self.models.setVerticalSpacing(18)
        self.box.addLayout(self.models)

        self.box.addWidget(label("Вызовы по времени", "section"))
        self.model_buttons = QHBoxLayout()
        self.model_buttons.setSpacing(8)
        self.box.addLayout(self.model_buttons)
        self.chart = Chart(core)
        self.box.addWidget(card(self.chart))

        self.box.addWidget(label("Правки и удаления", "section"))
        self.rechecks = QVBoxLayout()
        self.rechecks.setSpacing(6)
        self.rechecks.setContentsMargins(0, 0, 0, 0)
        self.box.addWidget(card(self._holder(self.rechecks)))
        self.box.addStretch()
        self._soon = QTimer(self, singleShot=True, interval=2000)
        self._soon.timeout.connect(self.refresh)
        self._chosen_model = ""

    @staticmethod
    def _holder(layout) -> QWidget:
        widget = QWidget()
        widget.setLayout(layout)
        return widget

    def on_show(self) -> None:
        self.refresh()

    def on_event(self, kind: str, data) -> None:
        if kind == "decision" and not self._soon.isActive():
            self._soon.start()

    def _set_period(self, key: str) -> None:
        self.period = key
        self.refresh()

    def refresh(self) -> None:
        for key, item in self.period_buttons.items():
            restyle(item, "main" if key == self.period else "small")
        self.core.ask(self, "stats", self.period, done=self.show_data)

    def show_data(self, data: dict) -> None:
        self.summary.setText(
            f"Пришло сообщений: {spaced(data['received'])}, из них заказов: "
            f"{spaced(data['sent'])}, отсеяно: {spaced(data['dropped'])}. "
            f"Потрачено на нейросети: {money(data['cost'])}.")
        clear(self.models)
        if not data["models"]:
            self.models.addWidget(card(label(
                "Вызовов нейросетей за это время не было. Статистика начинается с этой версии "
                "программы: старые вызовы не записывались.", "muted", wrap=True)), 0, 0)
        for number, m in enumerate(data["models"]):
            self.models.addWidget(self._model_card(m), number // 2, number % 2)
        clear(self.model_buttons)
        names = [m["model"] for m in data["models"]]
        if names and self._chosen_model not in names:
            self._chosen_model = names[0]
        for m in data["models"]:
            self.model_buttons.addWidget(button(
                m["name"], "main" if m["model"] == self._chosen_model else "small",
                lambda key=m["model"]: self._choose(key)))
        self.model_buttons.addStretch()
        if self._chosen_model:
            self.chart.show_model(self._chosen_model)
        self._show_rechecks(data["rechecks"])

    def _choose(self, model: str) -> None:
        self._chosen_model = model
        self.refresh()

    def _model_card(self, m: dict) -> QWidget:
        lines = [
            label(m["name"], "botname"),
            label(f"Посмотрела сообщений: {spaced(m['messages'])} · пропустила дальше: "
                  f"{spaced(m['passed'])} · отсеяла: {spaced(m['stopped'])}", "text", wrap=True),
            label(f"Повторных проверок после правок: {spaced(m['reruns'])}", "muted"),
            label(f"Токены: вход {tokens(m['input'])} · ответ {tokens(m['output'])} · "
                  f"запись в кэш {tokens(m['cache_write'])} · чтение из кэша "
                  f"{tokens(m['cache_read'])}", "muted", wrap=True),
            label(f"Потрачено: {money(m['cost'])}", "strong"),
            label(f"В среднем {m['per_hour']:.1f} вызовов в час · сегодня "
                  f"{spaced(m['totals']['today'])} · за неделю {spaced(m['totals']['week'])} · "
                  f"всего {spaced(m['totals']['all'])}", "muted", wrap=True),
            label("Паузы между вызовами: " + " · ".join(
                f"{name} {spaced(m['gaps'][key])}" for key, name in GAPS), "muted", wrap=True),
        ]
        return card(*lines, spacing=6)

    def _show_rechecks(self, r: dict) -> None:
        clear(self.rechecks)
        add = self.rechecks.addWidget
        add(label(f"Изменено сообщений: {spaced(r['edited'])} · дописано: {spaced(r['glued'])} "
                  f"· удалено: {spaced(r['deleted'])}", "text", wrap=True))
        add(label(f"Стали заказами после правки: {spaced(r['became_orders'])} · перестали быть "
                  f"заказами: {spaced(r['lost_orders'])} · проверили зря (ничего не "
                  f"изменилось): {spaced(r['wasted'])}", "text", wrap=True))
        for case in r["cases"].values():
            if case["count"]:
                add(label(f"{case['name']}: {spaced(case['count'])}, заказов после этого: "
                          f"{spaced(case['orders'])}", "muted", wrap=True))
        add(label(f"Повторные проверки стоили {money(r['cost'])}.", "strong"))
        for m in r["models"]:
            if m["reruns"]:
                add(label(f"{m['name']}: {spaced(m['reruns'])} повторных вызовов, "
                          f"{tokens(m['tokens'])} токенов, {money(m['cost'])}. Расход на эту "
                          f"модель вырос в {m['growth']:.2f} раза.", "muted", wrap=True))
