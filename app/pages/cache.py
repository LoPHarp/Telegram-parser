"""«Нужен ли кэш»: from the real pauses between calls, whether a cache pays off for each model."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from parser_core.stats import GAPS, MODE_NAMES, RULE

from ..widgets import Page, button, card, clear, label, row, spaced
from .stats import money

CURRENT = {"none": "сейчас без кэша", "5m": "сейчас кэш на 5 минут",
           "1h": "сейчас кэш на 1 час", "mixed": "сейчас у разных блоков по-разному", "": ""}


class CachePage(Page):
    back = Signal()
    open_prices = Signal()

    def __init__(self, core):
        super().__init__(core)
        self.box.addLayout(row(button(" Статистика", "link", self.back.emit, "back"), None))
        self.box.addWidget(label("Нужен ли кэш", "title"))
        self.box.addWidget(label(
            "Кэш запоминает начало запроса (задание блока), чтобы в следующий раз не платить "
            "за него полную цену. Запись в кэш стоит дороже обычного запроса, чтение из него "
            "намного дешевле. Ниже посчитано по настоящим вызовам за последнюю неделю, что "
            "выгоднее для каждой модели.", "muted", wrap=True))
        self.box.addWidget(card(label(RULE, "text", wrap=True)))
        self.list = QVBoxLayout()
        self.list.setSpacing(18)
        self.list.setContentsMargins(0, 0, 0, 0)
        holder = QWidget()
        holder.setLayout(self.list)
        self.box.addWidget(holder)
        self.note = label("", "good", wrap=True)
        self.box.addWidget(self.note)
        self.box.addLayout(row(button("Цены моделей", "small", self.open_prices.emit), None))
        self.box.addStretch()

    def on_show(self) -> None:
        self.note.clear()
        self.refresh()

    def refresh(self) -> None:
        self.core.ask(self, "cache_advice", done=self.show_data)

    def show_data(self, models: list[dict]) -> None:
        clear(self.list)
        if not models:
            self.list.addWidget(card(label("За последнюю неделю нейросети ещё не вызывались: "
                                           "советовать пока не из чего.", "muted", wrap=True)))
        for m in models:
            self.list.addWidget(self._model(m))

    def _model(self, m: dict) -> QWidget:
        costs = m["costs"]
        parts = [
            label(m["name"], "botname"),
            label(f"Вызовов за неделю: {spaced(m['calls'])}, в среднем {m['per_hour']:.1f} "
                  f"в час. {CURRENT[m['current']].capitalize()}.", "text", wrap=True),
            label("Паузы между вызовами: " + " · ".join(
                f"{name} {spaced(m['gaps'][key])}" for key, name in GAPS), "muted", wrap=True),
            label(f"Повторяющееся начало запроса: около {spaced(m['tokens'])} токенов.",
                  "muted"),
            label("Эта часть запросов стоила бы: " + " · ".join(
                f"{MODE_NAMES[key]} {money(costs[key])}" for key in ("none", "5m", "1h")),
                "muted", wrap=True),
            label(f"Совет: {m['best_name']}. {m['why']}", "strong", wrap=True),
        ]
        if m["current"] != m["best"] and m["calls"]:
            parts.append(_apply_button(self, m))
        return card(*parts, spacing=6)

    def _applied(self, name: str, mode: str, changed: int) -> None:
        self.note.setText(f"{name}: теперь {MODE_NAMES[mode]} (изменено блоков: {changed}). "
                          "Работает со следующего сообщения.")
        self.refresh()


def _apply_button(page: CachePage, m: dict) -> QWidget:
    holder = QWidget()
    holder.setLayout(row(button(
        f"Сделать: {m['best_name']}", "main",
        lambda: page.core.ask(page, "set_cache", m["model"], m["best"],
                              done=lambda n: page._applied(m["name"], m["best"], n))), None))
    return holder
