"""Statistics: money and messages, calls by time, and what each model did."""
from datetime import datetime, timedelta

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from parser_core.i18n import N_, tr
from parser_core.stats import GAPS, model_name

from .. import motion
from ..charts import NEUTRAL, Columns, Dot, Rows, model_color
from ..widgets import Flow, Page, button, card, clear, label, plural, row, spaced

PERIODS = (("today", N_("Сегодня")), ("week", N_("Неделя")), ("all", N_("Всё время")))
# one text for all of them: translators see the whole row
MONTHS = N_("января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря")
DAYS = N_("понедельник|вторник|среда|четверг|пятница|суббота|воскресенье")
SHORT_DAYS = N_("пн|вт|ср|чт|пт|сб|вс")
MEASURES = (("calls", N_("Вызовы")), ("cost", N_("Деньги")))
WIDE = 900  # narrower than this, the pairs of cards stand one under another


def money(value: float) -> str:
    return f"${value:.4f}" if value < 1 else f"${value:.2f}"


def short_money(value: float) -> str:
    """For large letters and the axis: no more digits than needed."""
    if not value:
        return "$0"
    if value >= 0.1:
        return f"${value:,.2f}".replace(",", " ")
    return f"${value:.4f}".rstrip("0")


def calls_text(count: int) -> str:
    return f"{spaced(count)} {plural(count, 'вызов', 'вызова', 'вызовов')}"


def percent(part: float, whole: float) -> str:
    if not whole or not part:
        return "0%"
    share = 100 * part / whole
    return tr("меньше 1%") if share < 1 else f"{share:.0f}%"


def one_of(names: str, number: int) -> str:
    return tr(names).split("|")[number]


def day_text(d: datetime) -> str:
    return f"{d.day} {one_of(MONTHS, d.month - 1)}"


def span_text(first: datetime, last: datetime) -> str:
    if first.date() == last.date():
        return day_text(first)
    if first.month == last.month:
        return f"{first.day}–{day_text(last)}"
    return f"{day_text(first)} – {day_text(last)}"


class Chart(QWidget):
    """Calls or money of all models by time: weeks, days, hours, minutes, each a click deeper."""

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.period = "week"
        self.measure = "calls"
        self.path: list[dict] = []  # the views opened by clicks, the last one is shown
        self.data: dict = {}
        self._asked = 0  # only the answer to the latest question is shown
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        self.back = button(tr("← Назад"), "small", self.go_back)
        self.earlier = button("‹", "small", lambda: self._move(-1))
        self.later = button("›", "small", lambda: self._move(1))
        self.earlier.setAccessibleName(tr("Раньше"))
        self.later.setAccessibleName(tr("Позже"))
        self.title = label("", "strong")
        self.measure_buttons = {
            key: button(tr(name), "chip", lambda k=key: self.set_measure(k))
            for key, name in MEASURES
        }
        for item in self.measure_buttons.values():
            item.setCheckable(True)
        box.addLayout(row(self.back, self.earlier, self.title, self.later, None,
                          *self.measure_buttons.values()))
        self.legend = Flow(18)
        self.hint = label("", "faint")
        line = QHBoxLayout()
        line.addLayout(self.legend, 1)
        line.addWidget(self.hint, 0, Qt.AlignTop)
        box.addLayout(line)
        self.bars = Columns()
        self.bars.picked.connect(self.pick)
        self.bars.left.connect(self.go_back)
        box.addWidget(self.bars)

    def set_period(self, period: str) -> None:
        self.period, self.path = period, []
        self.refresh(fresh=True)

    def set_measure(self, key: str) -> None:
        self.measure = key
        self._draw(fresh=True)

    def refresh(self, fresh: bool = False) -> None:
        self._asked += 1
        number = self._asked
        view = self.path[-1] if self.path else None
        self.core.ask(self, "timeline", self.period, view,
                      done=lambda data: number == self._asked and self._show(data, fresh))

    def _show(self, data: dict, fresh: bool) -> None:
        self.data = data
        self._draw(fresh)

    def pick(self, index: int) -> None:
        start = self.data["buckets"][index]["start"]
        deeper = {"weeks": {"kind": "days", "start": start, "count": 7},
                  "days": {"kind": "hours", "start": start},
                  "hours": {"kind": "minutes", "start": start}}.get(self.data["kind"])
        if deeper:
            self.path.append(deeper)
            self.refresh(fresh=True)

    def go_back(self) -> None:
        if self.path:
            self.path.pop()
            self.refresh(fresh=True)

    def _neighbor(self, step: int) -> dict | None:
        """The same kind of view one day, week or hour away; None in the future."""
        kind, start = self.data["kind"], datetime.fromtimestamp(self.data["start"])
        if kind == "minutes":
            moved = datetime.fromtimestamp(self.data["start"] + 3600 * step)
        else:
            moved = start + timedelta(days=step * (7 if kind == "days" else 1))
        if moved > datetime.now():
            return None
        view = {"kind": kind, "start": int(moved.timestamp())}
        return view | ({"count": self.data["count"]} if kind == "days" else {})

    def _movable(self) -> bool:
        return self.data["kind"] in ("hours", "minutes") or bool(self.path)

    def _move(self, step: int) -> None:
        if self.data and self._movable() and (view := self._neighbor(step)):
            if self.path:
                self.path[-1] = view
            else:
                self.path = [view]
            self.refresh(fresh=True)

    # --- what is shown ---

    def _draw(self, fresh: bool) -> None:
        if not self.data:
            return
        kind = self.data["kind"]
        for key, item in self.measure_buttons.items():
            item.setChecked(key == self.measure)
        self.back.setVisible(bool(self.path))
        self.earlier.setVisible(self._movable())
        self.later.setVisible(self._movable())
        self.later.setEnabled(self._movable() and self._neighbor(1) is not None)
        self.title.setText(self._title())
        self.hint.setText(
            {
                "weeks": tr("Нажмите на неделю, чтобы увидеть её по дням"),
                "days": tr("Нажмите на день, чтобы увидеть его по часам"),
                "hours": tr("Нажмите на час, чтобы увидеть его по минутам"),
            }.get(kind, "")
        )
        models = self.data["models"]
        clear(self.legend)
        for model in models:
            entry = QWidget()
            entry.setLayout(row(Dot(model_color(model)), label(model_name(model), "muted")))
            entry.layout().setContentsMargins(0, 0, 0, 0)
            self.legend.addWidget(entry)
        money_shown = self.measure == "cost"
        self.bars.show_columns(
            [self._column(b) for b in self.data["buckets"]],
            [(m, model_color(m)) for m in models],
            short_money if money_shown else lambda v: spaced(int(v)),
            whole=not money_shown, clickable=kind != "minutes", fresh=fresh)

    def _title(self) -> str:
        first = datetime.fromtimestamp(self.data["start"])
        kind = self.data["kind"]
        if kind == "hours":
            return f"{day_text(first)}, {one_of(DAYS, first.weekday())}"
        if kind == "minutes":
            return f"{day_text(first)}, {self._hour(first)}"
        last = datetime.fromtimestamp(self.data["buckets"][-1]["start"])
        if kind == "weeks":
            last += timedelta(days=6)
        return span_text(first, last)

    @staticmethod
    def _hour(d: datetime) -> str:
        return f"{d.hour}:00–{d.hour + 1}:00"

    def _column(self, bucket: dict) -> dict:
        d, kind = datetime.fromtimestamp(bucket["start"]), self.data["kind"]
        if kind == "hours":
            name, title = str(bucket["hour"]), f"{bucket['hour']}:00–{bucket['hour'] + 1}:00"
        elif kind == "minutes":
            name, title = f":{d.minute:02d}" if d.minute % 5 == 0 else "", f"{d:%H:%M}"
        elif kind == "days":
            few = len(self.data["buckets"]) <= 7
            name = f"{one_of(SHORT_DAYS, d.weekday())}, {d.day}" if few else str(d.day)
            title = f"{day_text(d)}, {one_of(DAYS, d.weekday())}"
        else:
            name, title = f"{d.day}.{d.month:02d}", span_text(d, d + timedelta(days=6))
        used = [(m, *bucket["models"][m]) for m in self.data["models"] if m in bucket["models"]]
        count, cost = sum(u[1] for u in used), sum(u[2] for u in used)
        return {
            "label": name,
            "title": title,
            "wide": kind == "minutes",
            "values": {m: (c if self.measure == "calls" else price) for m, c, price in used},
            "lines": [
                (model_color(m), f"{model_name(m)}: {calls_text(c)}, {money(price)}")
                for m, c, price in used
            ],
            "total": tr("Всего: {}, {}", calls_text(count), money(cost))
            if used
            else tr("Вызовов не было"),
        }


class StatsPage(Page):
    back = Signal()
    open_cache = Signal()

    def __init__(self, core):
        super().__init__(core)
        self.period = "week"
        self.data: dict = {}
        self._fresh = False  # just opened: the numbers count up and the bars grow
        self._opened: set[str] = set()  # the models whose details are unfolded
        self.box.addLayout(row(button(tr(" Все схемы"), "link", self.back.emit, "back"), None))
        top = QHBoxLayout()
        top.addWidget(label(tr("Статистика"), "title"))
        top.addStretch()
        top.addWidget(button(tr("Нужен ли кэш?"), "", self.open_cache.emit), 0, Qt.AlignVCenter)
        self.box.addLayout(top)
        self.period_buttons = {key: button(tr(name), "tab", lambda k=key: self._set_period(k))
                               for key, name in PERIODS}
        for item in self.period_buttons.values():
            item.setCheckable(True)
        self.box.addLayout(row(*self.period_buttons.values(), None, spacing=6))
        self.since = label("", "faint", wrap=True)
        self.box.addWidget(self.since)

        self.tiles = self._grid()
        self.numbers = {}
        self.tile_cards = []
        for key, name in (("cost", tr("Потрачено")), ("checked", tr("Проверено нейросетями")),
                          ("orders", tr("Найдено заказов")), ("price", tr("Цена одного заказа"))):
            self.numbers[key] = label("", "title")
            self.tile_cards.append(card(label(name, "muted"), self.numbers[key], spacing=4))

        self.box.addWidget(label(tr("Нейросети по времени"), "section"))
        self.chart = Chart(core)
        self.box.addWidget(card(self.chart))

        self.pair = self._grid()
        self.funnel, self.spending = Rows(), Rows()
        self.pair_cards = [
            card(label(tr("Путь сообщений"), "caption"), self.funnel, self._stretch(), spacing=16),
            card(label(tr("Расходы по моделям"), "caption"), self.spending, self._stretch(),
                 spacing=16)]

        self.models_title = label(tr("Что сделала каждая модель"), "section")
        self.box.addWidget(self.models_title)
        self.models = self._grid()
        self.model_cards: list[QWidget] = []

        self.changes_title = label(tr("Правки и удаления"), "section")
        self.box.addWidget(self.changes_title)
        self.rechecks = QVBoxLayout()
        self.rechecks.setSpacing(6)
        self.rechecks.setContentsMargins(0, 0, 0, 0)
        holder = QWidget()
        holder.setLayout(self.rechecks)
        self.changes_card = card(holder)
        self.box.addWidget(self.changes_card)
        self.box.addStretch()
        self._soon = QTimer(self, singleShot=True, interval=2000)
        self._soon.timeout.connect(self.refresh)
        self._columns = self._tiles = 0
        self._place()

    def _grid(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(18)
        self.box.addLayout(grid)
        return grid

    @staticmethod
    def _stretch() -> QWidget:
        """Keeps the bars at the top when the card beside is taller."""
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(0, 0, 0, 0)
        box.addStretch()
        return widget

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        """Side by side while there is room."""
        columns = 2 if self.width() >= WIDE else 1
        tiles = 4 if columns == 2 and self._tiles_fit() else 2
        if (columns, tiles) == (self._columns, self._tiles):
            return
        self._columns, self._tiles = columns, tiles
        for grid, items, count in ((self.tiles, self.tile_cards, tiles),
                                   (self.pair, self.pair_cards, columns),
                                   (self.models, self.model_cards, columns)):
            self._fill(grid, items, count)

    def _tiles_fit(self) -> bool:
        """The four numbers in one line; the captions are longer in some languages."""
        sides = self.box.contentsMargins()
        room = self.width() - sides.left() - sides.right() - 3 * self.tiles.horizontalSpacing()
        return sum(item.minimumSizeHint().width() for item in self.tile_cards) <= room - 12

    @staticmethod
    def _fill(grid: QGridLayout, items: list[QWidget], count: int) -> None:
        while grid.takeAt(0):
            pass
        for number in range(4):
            grid.setColumnStretch(number, 1 if number < count else 0)
        for number, item in enumerate(items):
            grid.addWidget(item, number // count, number % count)

    def on_show(self) -> None:
        self.chart.path = []
        self.chart.period = self.period
        self.refresh(fresh=True)

    def on_event(self, kind: str, data) -> None:
        if kind == "decision" and not self._soon.isActive():
            self._soon.start()

    def _set_period(self, key: str) -> None:
        self.period = key
        self.chart.path = []
        self.chart.period = key
        self.refresh(fresh=True)

    def refresh(self, fresh: bool = False) -> None:
        for key, item in self.period_buttons.items():
            item.setChecked(key == self.period)
        self._fresh = self._fresh or fresh
        self.core.ask(self, "stats", self.period, done=self.show_data)
        self.chart.refresh(fresh)

    def show_data(self, data: dict) -> None:
        if data["period"] != self.period:
            return  # the answer to an older question
        self.data = data
        first = data["counted_from"]
        self.since.setVisible(first is not None)
        if first is not None:
            d = datetime.fromtimestamp(first)
            self.since.setText(tr("Считается с {}, {:%H:%M}, с первого записанного вызова "
                                  "нейросети.", day_text(d), d))
        orders = data["sent"]
        count = lambda v: spaced(round(v))  # noqa: E731
        for key, value, text in (
                ("cost", data["cost"], short_money), ("checked", data["checked"], count),
                ("orders", orders, count),
                ("price", data["cost"] / orders if orders else None, short_money)):
            self._show_number(key, value, text)
        self._place()
        received = data["received"]
        steps = [(tr("Пришло сообщений"), received, NEUTRAL)]
        steps += [(tr("Проверила {}", m['name']), m["messages"], model_color(m["model"]))
                  for m in data["models"]]
        steps.append((tr("Заказы"), orders, "#e4e4e0"))
        fresh, self._fresh = self._fresh, False
        self.funnel.show_rows([
            (name, value, spaced(value) if not number or not received else
             f"{spaced(value)} · {percent(value, received)}", color)
            for number, (name, value, color) in enumerate(steps)], fresh)
        self.spending.show_rows([
            (m["name"], m["cost"], f"{money(m['cost'])} · {percent(m['cost'], data['cost'])}",
             model_color(m["model"])) for m in data["models"]]
            or [(tr("Расходов не было"), 0, "$0", NEUTRAL)], fresh)
        self._show_models()
        self._show_changes(data["rechecks"], data["recheck_on"])

    def _show_number(self, key: str, value: float | None, text) -> None:
        """Counts up when the page has just been opened; later it simply changes."""
        if value is None:
            motion.count_up(self.numbers[key], 0, lambda _: "—")
        elif self._fresh:
            motion.count_up(self.numbers[key], value, text)
        elif not getattr(self.numbers[key], "counting", None):
            self.numbers[key].setText(text(value))

    def _show_models(self) -> None:
        clear(self.models)
        self.model_cards = [self._model_card(m) for m in self.data["models"]]
        self.models_title.setVisible(bool(self.model_cards))
        self._fill(self.models, self.model_cards, self._columns)

    def _unfold(self, model: str) -> None:
        self._opened ^= {model}
        self._show_models()

    def _model_card(self, m: dict) -> QWidget:
        opened = m["model"] in self._opened
        head = QWidget()
        line = row(Dot(model_color(m["model"])), label(m["name"], "botname"), None,
                   button(tr("Свернуть") if opened else tr("Подробнее"), "link",
                          lambda: self._unfold(m["model"])))
        head.setLayout(line)
        lines = [
            head,
            label(tr("Проверено: {} · пропущено дальше: {} · отсеяно: {}", spaced(m['messages']),
                     spaced(m['passed']), spaced(m['stopped'])), "text", wrap=True),
            label(tr("Потрачено: {}", money(m['cost'])), "strong")]
        if self.data["recheck_on"]:
            lines.append(
                label(tr("Повторных проверок после правок: {}", spaced(m["reruns"])), "muted")
            )
        if opened:
            lines += [
                label(
                    tr(
                        "Токены: вход {} · ответ {} · запись в кэш {} · чтение из кэша {}",
                        spaced(m["input"]),
                        spaced(m["output"]),
                        spaced(m["cache_write"]),
                        spaced(m["cache_read"]),
                    ),
                    "muted",
                    wrap=True,
                ),
                label(
                    tr(
                        "В среднем {:.1f} вызовов в час · сегодня {} · за неделю {} · всего {}",
                        m["per_hour"],
                        spaced(m["totals"]["today"]),
                        spaced(m["totals"]["week"]),
                        spaced(m["totals"]["all"]),
                    ),
                    "muted",
                    wrap=True,
                ),
                label(
                    tr("Паузы между вызовами: ")
                    + " · ".join(f"{tr(name)} {spaced(m['gaps'][key])}" for key, name in GAPS),
                    "muted",
                    wrap=True,
                ),
            ]
        lines.append(self._stretch())
        return card(*lines, spacing=6)

    def _show_changes(self, r: dict, recheck_on: bool) -> None:
        """What rechecks cost is told only while some scheme has them on."""
        clear(self.rechecks)
        shown = any(r[key] for key in ("edited", "glued", "deleted"))
        self.changes_title.setVisible(shown)
        self.changes_card.setVisible(shown)
        if not shown:
            return
        add = self.rechecks.addWidget
        add(label(tr("Изменено сообщений: {} · дописано: {} · удалено: {}", spaced(r['edited']),
                     spaced(r['glued']), spaced(r['deleted'])), "text", wrap=True))
        if not recheck_on:
            return
        add(label(tr("Стали заказами после правки: {} · перестали быть заказами: {} · проверили "
                     "зря (ничего не изменилось): {}", spaced(r['became_orders']),
                     spaced(r['lost_orders']), spaced(r['wasted'])), "text", wrap=True))
        for case in r["cases"].values():
            if case["count"]:
                add(label(tr("{}: {}, заказов после этого: {}", case['name'],
                             spaced(case['count']), spaced(case['orders'])), "muted", wrap=True))
        add(label(tr("Повторные проверки стоили {}.", money(r['cost'])), "strong"))
        for m in r["models"]:
            if m["reruns"]:
                add(
                    label(
                        tr(
                            "{}: {} повторных вызовов, {} токенов, {}. Расход на эту модель "
                            "вырос в {:.2f} раза.",
                            m["name"],
                            spaced(m["reruns"]),
                            spaced(m["tokens"]),
                            money(m["cost"]),
                            m["growth"],
                        ),
                        "muted",
                        wrap=True,
                    )
                )
