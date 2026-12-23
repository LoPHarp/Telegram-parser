"""Choosing a block's model: all the companies' models with prices and a search."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from parser_core.blocks import Block, estimate_cost
from parser_core.i18n import N_, tr
from parser_core.providers import COMPANIES, with_company

from .. import icons, theme
from ..widgets import Clickable, Flow, button, clear, label, row, scrolled, spaced

FEW, MANY = 5, 60  # models of one company: among the others, and when only it is shown
AVERAGE = 250  # letters in a message: for the approximate price
FOR_THOUSAND = N_("≈ {} за 1000 сообщений")


def dollars(value: float) -> str:
    """$0.10, $2, $0.0004: short, but never rounded to nothing."""
    if value >= 0.1:
        return f"${value:.2f}".removesuffix(".00")
    return f"${value:.2g}" if value >= 0.0001 or not value else f"${value:.5f}"


def price_text(prices: dict | None) -> str:
    if not prices:
        return tr("цена неизвестна, её можно вписать в общих настройках")
    return tr("вход {}, ответ {} за миллион токенов", dollars(prices["input"]),
              dollars(prices["output"]))


def cost_of(block: dict, model: str, prices: dict | None, messages: int = 1000) -> float | None:
    """What so many messages would cost about, if this block asked this model."""
    if prices is None:
        return None
    return estimate_cost([Block.load(block | {"model": model})], messages, AVERAGE,
                         {model: prices})


class ModelField(Clickable):
    """In the block's form: the chosen model and its price; a click opens the whole list."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.model = ""
        line = QHBoxLayout(self)
        line.setContentsMargins(18, 12, 14, 12)
        line.setSpacing(12)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.name = label("", "strong", wrap=True)
        self.price = label("", "muted", wrap=True)
        texts.addWidget(self.name)
        texts.addWidget(self.price)
        line.addLayout(texts, 1)
        arrow = QLabel()
        arrow.setPixmap(icons.pixmap("next", 18, theme.FAINT))
        line.addWidget(arrow)

    def set_model(self, model: str) -> None:
        self.model = model
        self.name.setText(with_company(model))
        self.setAccessibleName(tr("Нейросеть") + ": " + self.name.text())
        self.changed.emit()

    def show_cost(self, cost: float | None) -> None:
        self.price.setText(tr("цена неизвестна") if cost is None
                           else tr(FOR_THOUSAND, dollars(cost)))


class ModelPicker(QWidget):
    chosen = Signal(str)
    back = Signal()
    open_keys = Signal(str)  # the company whose key is missing

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.block: dict = {}
        self.models: list[dict] = []
        self.company = ""  # only its models are shown; "": everybody's
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        outer.addWidget(scrolled(content))
        box = QVBoxLayout(content)
        box.setContentsMargins(32, 6, 24, 24)
        box.setSpacing(12)
        self.update_button = button(tr("Обновить список"), "small", lambda: self._update(True))
        box.addLayout(row(button(tr(" К блоку"), "link", self.back.emit, "back"), None,
                          self.update_button))
        box.addWidget(label(tr("Выбор нейросети"), "section"))
        self.note = label("", "muted", wrap=True)
        box.addWidget(self.note)
        self.search = QLineEdit(placeholderText=tr("Найти модель"))
        self.search.setProperty("kind", "search")
        self.search.textChanged.connect(lambda _: self._draw())
        box.addWidget(self.search)
        chips = Flow()
        self.chips = {}
        for key, name in (("", tr("Все")), *((c.id, c.name) for c in COMPANIES.values())):
            chip = button(name, "chip", lambda k=key: self.show_company(k))
            chip.setCheckable(True)
            self.chips[key] = chip
            chips.addWidget(chip)
        box.addLayout(chips)
        self.list = QVBoxLayout()
        self.list.setContentsMargins(0, 4, 0, 0)
        self.list.setSpacing(8)
        box.addLayout(self.list)
        box.addStretch()

    def open(self, block: dict) -> None:
        """block: as it is in the form now, the prices are counted for its own prompt."""
        self.block, self.company = block, ""
        self.search.clear()
        self.note.setText(tr("Цена примерная: для задания этого блока и коротких сообщений. "
                             "Первому блоку обычно хватает самой дешёвой модели."))
        self._load()
        self._update(False)

    def _load(self) -> None:
        self.core.ask(self, "models", done=self._show)

    def _show(self, models: list[dict]) -> None:
        self.models = models
        self._draw()

    def _update(self, force: bool) -> None:
        self.update_button.setEnabled(False)

        def done(failed: str) -> None:
            self.update_button.setEnabled(True)
            if force:
                self.note.setText(tr("Не ответили: {}. Их список остался прежним.", failed)
                                  if failed else tr("Список моделей и цены обновлены."))
            self._load()

        def broken(text: str) -> None:
            self.update_button.setEnabled(True)
            self.note.setText(text)

        self.core.ask(self, "refresh_models", force, done=done, failed=broken)

    def show_company(self, company: str) -> None:
        self.company = company
        self._draw()

    def _draw(self) -> None:
        for key, chip in self.chips.items():
            chip.setChecked(key == self.company)
        clear(self.list)
        words = self.search.text().lower().split()
        ready = sorted(COMPANIES, key=lambda c: not any(
            m["has_key"] for m in self.models if m["company"] == c))  # those with keys first
        shown = 0
        for company in ready if not self.company else [self.company]:
            found = [m for m in self.models if m["company"] == company and all(
                w in f"{m['name']} {m['company_name']} {m['id']}".lower() for w in words)]
            if not found:
                continue
            limit = MANY if self.company or words else FEW
            self._head(company, found[0]["has_key"])
            for m in found[:limit]:
                self.list.addWidget(self._row(m))
            shown += 1
            if len(found) > limit:
                if limit == FEW:
                    more = button(tr("Все модели {}: {}", found[0]["company_name"],
                                     spaced(len(found))), "small",
                                  lambda c=company: self.show_company(c))
                    self.list.addLayout(row(more, None))
                else:
                    self.list.addWidget(label(tr(
                        "Показаны {} из {}. Напишите название в поиске, чтобы найти остальные.",
                        limit, spaced(len(found))), "faint", wrap=True))
            self.list.addSpacing(10)
        if not shown and self.models:
            self.list.addWidget(label(tr("Такой модели нет."), "muted"))

    def _head(self, company: str, has_key: bool) -> None:
        name = COMPANIES[company].name
        if has_key:
            self.list.addWidget(label(name, "caption"))
            return
        self.list.addLayout(row(label(name, "caption"), None, button(
            tr("Добавить ключ {}", name), "small", lambda: self.open_keys.emit(company))))

    def _row(self, m: dict) -> Clickable:
        item = Clickable()
        line = QHBoxLayout(item)
        line.setContentsMargins(20, 12, 18, 12)
        line.setSpacing(14)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(label(m["name"], "strong", wrap=True))
        texts.addWidget(label(price_text(m["prices"]), "muted", wrap=True))
        line.addLayout(texts, 1)
        cost = cost_of(self.block, m["id"], m["prices"])
        side = QVBoxLayout()
        side.setSpacing(2)
        if cost is not None:
            side.addWidget(label(tr(FOR_THOUSAND, dollars(cost)), "text"), 0, Qt.AlignRight)
        if m["id"] == self.block.get("model"):
            side.addWidget(label(tr("Выбрана"), "good"), 0, Qt.AlignRight)
        elif not m["has_key"]:
            side.addWidget(label(tr("Нужен ключ"), "faint"), 0, Qt.AlignRight)
        line.addLayout(side)
        item.model = m["id"]
        if m["has_key"] or m["id"] == self.block.get("model"):
            item.clicked.connect(lambda: self.chosen.emit(m["id"]))
        else:
            item.clicked.connect(lambda: self.open_keys.emit(m["company"]))
        return item
