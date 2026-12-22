"""«Нужен ли кэш»: from the real pauses between calls, whether a cache pays off for each model."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from parser_core.i18n import N_, tr
from parser_core.stats import GAPS, MODE_NAMES, RULE

from ..widgets import Page, button, card, clear, label, row, spaced
from .stats import money

CURRENT = {
    "none": N_("Сейчас без кэша"),
    "5m": N_("Сейчас кэш на 5 минут"),
    "1h": N_("Сейчас кэш на 1 час"),
    "mixed": N_("Сейчас у разных блоков по-разному"),
    "": "",
}


class CachePage(Page):
    back = Signal()
    open_prices = Signal()

    def __init__(self, core):
        super().__init__(core)
        self.box.addLayout(row(button(tr(" Статистика"), "link", self.back.emit, "back"), None))
        self.box.addWidget(label(tr("Нужен ли кэш"), "title"))
        self.box.addWidget(label(
            tr("Кэш запоминает начало запроса (задание блока), чтобы в следующий раз не платить "
               "за него полную цену. Запись в кэш стоит дороже обычного запроса, чтение из него "
               "намного дешевле. Ниже посчитано по настоящим вызовам за последнюю неделю, что "
               "выгоднее для каждой модели."), "muted", wrap=True))
        self.box.addWidget(card(label(tr(RULE), "text", wrap=True)))
        self.list = QVBoxLayout()
        self.list.setSpacing(18)
        self.list.setContentsMargins(0, 0, 0, 0)
        holder = QWidget()
        holder.setLayout(self.list)
        self.box.addWidget(holder)
        self.note = label("", "good", wrap=True)
        self.box.addWidget(self.note)
        self.box.addLayout(row(button(tr("Цены моделей"), "small", self.open_prices.emit), None))
        self.box.addStretch()

    def on_show(self) -> None:
        self.note.clear()
        self.refresh()

    def refresh(self) -> None:
        self.core.ask(self, "cache_advice", done=self.show_data)

    def show_data(self, models: list[dict]) -> None:
        clear(self.list)
        if not models:
            self.list.addWidget(card(label(tr("За последнюю неделю нейросети ещё не вызывались: "
                                              "советовать пока не из чего."), "muted", wrap=True)))
        for m in models:
            self.list.addWidget(self._model(m))

    def _model(self, m: dict) -> QWidget:
        costs = m["costs"]
        parts = [
            label(m["name"], "botname"),
            label(tr("Вызовов за неделю: {}, в среднем {:.1f} в час. {}.", spaced(m['calls']),
                     m['per_hour'], tr(CURRENT[m['current']])), "text", wrap=True),
            label(tr("Паузы между вызовами: ") + " · ".join(
                f"{tr(name)} {spaced(m['gaps'][key])}" for key, name in GAPS), "muted", wrap=True),
            label(tr("Повторяющееся начало запроса: около {} токенов.", spaced(m['tokens'])),
                  "muted"),
            label(tr("Эта часть запросов стоила бы: ") + " · ".join(
                f"{tr(MODE_NAMES[key])} {money(costs[key])}" for key in ("none", "5m", "1h")),
                "muted", wrap=True),
            label(tr("Совет: {}. {}", m['best_name'], m['why']), "strong", wrap=True),
        ]
        if m["current"] != m["best"] and m["calls"]:
            parts.append(_apply_button(self, m))
        return card(*parts, spacing=6)

    def _applied(self, name: str, mode: str, changed: int) -> None:
        self.note.setText(tr("{}: теперь {} (изменено блоков: {}). Работает со следующего "
                             "сообщения.", name, tr(MODE_NAMES[mode]), changed))
        self.refresh()


def _apply_button(page: CachePage, m: dict) -> QWidget:
    holder = QWidget()
    holder.setLayout(row(button(
        tr("Сделать: {}", m['best_name']), "main",
        lambda: page.core.ask(page, "set_cache", m["model"], m["best"],
                              done=lambda n: page._applied(m["name"], m["best"], n))), None))
    return holder
