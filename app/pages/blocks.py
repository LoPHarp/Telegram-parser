"""A scheme's AI chain: the list of blocks and the editor of one block with a preview."""
from copy import deepcopy

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parser_core.ai import CACHE_MODES, is_claude
from parser_core.blocks import (
    KINDS,
    OPERATORS,
    Block,
    describe,
    marks_before,
    render,
    sample_values,
)
from parser_core.i18n import N_, tr
from parser_core.marks import ANSWER, shown, translated
from parser_core.providers import with_company

from ..widgets import (
    Clickable,
    Flow,
    Page,
    SideBySide,
    ToggleRow,
    button,
    card,
    clear,
    label,
    restyle,
    row,
    scrolled,
)
from .models import ModelField, ModelPicker, cost_of, dollars

NO_FILTER = N_("Этот блок ничего не отсеивает: все сообщения пойдут дальше, к следующей нейросети. "
               "Чтобы отсеивать, включите «Ответ по полям» и добавьте условие.")


def combo(width: int = 6) -> QComboBox:
    """A dropdown that may shrink: long names must not push the form off the screen."""
    result = QComboBox()
    result.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    result.setMinimumContentsLength(width)
    result.setCursor(Qt.PointingHandCursor)
    return result


class FieldRow(QFrame):
    """One answer field: name, kind, a hint for the model and, for a choice, the options."""

    changed = Signal()
    removed = Signal(object)

    def __init__(self, data: dict):
        super().__init__()
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 12, 12)
        box.setSpacing(8)
        self.name = QLineEdit(data.get("name", ""), placeholderText=tr("Название поля"))
        self.name.setMaxLength(40)
        self.kind = combo(15)
        for key, text in KINDS.items():
            self.kind.addItem(tr(text), key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(data.get("kind", "bool"))))
        remove = button("✕", "icon", lambda: self.removed.emit(self))
        remove.setToolTip(tr("Убрать поле"))
        box.addLayout(row(self.name, self.kind, remove, spacing=8))
        self.hint = QLineEdit(data.get("hint", ""), placeholderText=tr("Что писать в это поле"))
        self.options = QLineEdit(", ".join(data.get("options", [])),
                                 placeholderText=tr("Варианты через запятую: крупный, мелкий"))
        box.addWidget(self.hint)
        box.addWidget(self.options)
        for widget in (self.name, self.hint, self.options):
            widget.textChanged.connect(lambda _: self.changed.emit())
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._kind_changed()

    def _kind_changed(self) -> None:
        self.options.setVisible(self.kind.currentData() == "choice")
        self.changed.emit()

    def value(self) -> dict:
        return {"name": " ".join(self.name.text().split()).lower(), "kind": self.kind.currentData(),
                "hint": self.hint.text().strip(),
                "options": [o.strip() for o in self.options.text().split(",") if o.strip()]}


class ConditionRow(QFrame):
    """«пропускать, если [поле] [= да]»."""

    changed = Signal()
    removed = Signal(object)

    def __init__(self, data: dict, fields: list[dict]):
        super().__init__()
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 12, 12)
        box.setSpacing(8)
        self.field = combo()
        self.op = combo()
        self.value = QLineEdit(data.get("value", ""))
        remove = button("✕", "icon", lambda: self.removed.emit(self))
        remove.setToolTip(tr("Убрать условие"))
        first = row(spacing=8)
        first.addWidget(self.field, 1)
        first.addWidget(remove)
        second = row(spacing=8)
        second.addWidget(self.op, 1)
        second.addWidget(self.value, 1)
        box.addLayout(first)
        box.addLayout(second)
        self._wanted_op = data.get("op", "yes")
        self.set_fields(fields, data.get("field", ""))
        self.field.currentIndexChanged.connect(self._field_changed)
        self.op.currentIndexChanged.connect(self._op_changed)
        self.value.textChanged.connect(lambda _: self.changed.emit())

    def set_fields(self, fields: list[dict], chosen: str | None = None) -> None:
        """Called when the answer fields change; keeps the choice if it still exists."""
        chosen = self.field.currentData() if chosen is None else chosen
        self._kinds = {f["name"]: f["kind"] for f in fields if f["name"]}
        self.field.blockSignals(True)
        self.field.clear()
        for name in self._kinds:
            self.field.addItem(name, name)
        self.field.setCurrentIndex(max(0, self.field.findData(chosen)))
        self.field.blockSignals(False)
        self._field_changed()

    def _field_changed(self) -> None:
        kind = self._kinds.get(self.field.currentData(), "bool")
        wanted = self.op.currentData() or self._wanted_op
        self.op.blockSignals(True)
        self.op.clear()
        for key, text in OPERATORS[kind].items():
            self.op.addItem(tr(text), key)
        self.op.setCurrentIndex(max(0, self.op.findData(wanted)))
        self.op.blockSignals(False)
        self._op_changed()

    def _op_changed(self) -> None:
        op = self.op.currentData()
        self.value.setVisible(op in ("ge", "le", "in", "has"))
        self.value.setPlaceholderText({"ge": tr("число"), "le": tr("число"),
                                       "in": tr("варианты через запятую"),
                                       "has": tr("слово")}.get(op, ""))
        self.changed.emit()

    def value_dict(self) -> dict:
        op = self.op.currentData() or "yes"
        return {"field": self.field.currentData() or "", "op": op,
                "value": self.value.text().strip() if op in ("ge", "le", "in", "has") else ""}


class BlockEditor(QWidget):
    """Left: the block's settings. Right: what goes to the model, on a made-up message."""

    saved = Signal(list)  # the whole chain
    back = Signal()
    pick_model = Signal()

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.bot_id = ""
        self.blocks: list[dict] = []
        self.index = 0
        self.prices: dict[str, dict | None] = {}  # by model
        self.fields: list[FieldRow] = []
        self.conditions: list[ConditionRow] = []
        self._preview_timer = QTimer(self, singleShot=True, interval=150)
        self._preview_timer.timeout.connect(self._update_preview)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        form = QWidget()
        box = QVBoxLayout(form)
        box.setContentsMargins(32, 6, 22, 30)
        box.setSpacing(12)
        self.box = box
        box.addLayout(row(button(tr(" Все блоки"), "link", self._leave, "back"), None))
        self.step = label("", "step")
        box.addWidget(self.step)
        self.warning = label(tr(NO_FILTER), "warn", wrap=True)
        box.addWidget(self.warning)
        self.name = QLineEdit(placeholderText=tr("Название блока"))
        self.name.setMaxLength(60)
        self.model = ModelField()
        self.model.clicked.connect(self.pick_model.emit)
        box.addWidget(label(tr("Название"), "strong"))
        box.addWidget(self.name)
        box.addWidget(label(tr("Нейросеть"), "strong"))
        box.addWidget(self.model)
        self.cache = combo(18)
        for key, text in CACHE_MODES.items():
            self.cache.addItem(tr(text), key)
        self.cache_box = QWidget()  # the other companies keep the cache by themselves
        inside = QVBoxLayout(self.cache_box)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(12)
        inside.addWidget(label(tr("Кэш"), "strong"))
        inside.addWidget(self.cache)
        inside.addWidget(label(tr("Нужен ли он, подскажет страница «Нужен ли кэш» в "
                                  "статистике: она считает по настоящим паузам между вызовами."),
                               "faint", wrap=True))
        box.addWidget(self.cache_box)
        box.addWidget(label(tr("Задание для нейросети"), "strong"))
        self.prompt = QPlainTextEdit()
        self.prompt.setMinimumHeight(220)
        self.prompt.setPlaceholderText(tr("Например: Это заказ на ремонт? Сообщение: {{текст}}"))
        box.addWidget(self.prompt)
        box.addWidget(label(tr("Вставить в задание (туда, где курсор):"), "muted"))
        self.marks_holder = QWidget()
        self.marks = Flow(6)
        self.marks_holder.setLayout(self.marks)
        box.addWidget(self.marks_holder)

        self.use_fields = ToggleRow(
            tr("Ответ по полям"),
            tr("Нейросеть не пишет текст, а заполняет поля. По ним блок отсеивает сообщения, "
               "а следующие блоки и карточка могут их показать."))
        box.addWidget(self.use_fields)
        self.fields_box = QWidget()
        inner = QVBoxLayout(self.fields_box)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(10)
        inner.addWidget(label(tr("Поля ответа"), "strong"))
        self.field_list = QVBoxLayout()
        self.field_list.setSpacing(8)
        inner.addLayout(self.field_list)
        inner.addLayout(row(button(tr("+ Поле"), "small", self._add_field), None))
        inner.addSpacing(6)
        inner.addWidget(label(tr("Пропускать дальше, только если"), "strong"))
        inner.addWidget(
            label(
                tr("Все условия должны выполняться. Нет условий: блок пропускает всё."),
                "muted",
                wrap=True,
            )
        )
        self.condition_list = QVBoxLayout()
        self.condition_list.setSpacing(8)
        inner.addLayout(self.condition_list)
        self.add_condition = button(tr("+ Условие"), "small", self._add_condition)
        inner.addLayout(row(self.add_condition, None))
        box.addWidget(self.fields_box)

        self.save_button = button(tr("Сохранить"), "main", self.save)
        self.note = label("", "good", wrap=True)
        box.addSpacing(8)
        box.addLayout(row(self.save_button, None))
        box.addWidget(self.note)
        box.addStretch()

        side = QWidget()
        side.setMinimumWidth(300)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 6, 24, 24)
        column.setSpacing(8)
        column.addWidget(label(tr("Что уйдёт нейросети"), "strong"))
        column.addWidget(label(tr("Пример на выдуманном сообщении"), "faint", wrap=True))
        self.preview = QPlainTextEdit(readOnly=True)
        self.preview.setProperty("kind", "preview")
        column.addWidget(self.preview, 3)
        column.addWidget(label(tr("Ответ нейросети"), "strong"))
        self.answer = QPlainTextEdit(readOnly=True)
        self.answer.setProperty("kind", "preview")
        column.addWidget(self.answer, 1)
        self.try_button = button(tr("Проверить модель"), "small", self.try_model)
        self.try_note = label("", "faint", wrap=True)
        column.addLayout(row(self.try_button, None))
        column.addWidget(self.try_note)
        outer.addWidget(SideBySide(form, side, below=32))

        for widget in (self.name, ):
            widget.textChanged.connect(lambda _: self._changed())
        self.prompt.textChanged.connect(self._changed)
        self.model.changed.connect(self._model_changed)
        self.use_fields.changed.connect(self._fields_switched)

    # --- opening and saving ---

    def edit(self, bot_id: str, blocks: list[dict], index: int) -> None:
        self.bot_id, self.blocks, self.index = bot_id, deepcopy(blocks), index
        block = self.blocks[index]
        self.step.setText(tr("БЛОК {} ИЗ {}", index + 1, len(self.blocks)))
        self.name.setText(block["name"])
        self.model.set_model(block["model"])
        self.cache.setCurrentIndex(max(0, self.cache.findData(block.get("cache", "auto"))))
        self.prompt.setPlainText(block["prompt"])
        self.use_fields.toggle.set_quietly(block["use_fields"])
        clear(self.field_list)
        self.fields = []
        for data in block["fields"]:
            self._add_field(data)
        clear(self.condition_list)
        self.conditions = []
        for data in block["conditions"]:
            self._add_condition(data)
        self._draw_marks()
        self.note.clear()
        self.try_button.setEnabled(True)
        self._fields_switched(block["use_fields"], quiet=True)
        self._update_preview()
        self.core.ask(self, "models", done=self._show_prices)

    def _show_prices(self, models: list[dict]) -> None:
        self.prices = {m["id"]: m["prices"] for m in models}
        self._show_cost()
        self._tell_price()

    def _show_cost(self) -> None:
        if self.blocks and self.prices:
            model = self.model.model
            self.model.show_cost(cost_of(self.current(), model, self.prices.get(model)))

    def _model_changed(self) -> None:
        self.cache_box.setVisible(is_claude(self.model.model))
        self._changed()

    def current(self) -> dict:
        return {"name": " ".join(self.name.text().split()), "model": self.model.model,
                "cache": self.cache.currentData(),
                "prompt": self.prompt.toPlainText(),
                "use_fields": self.use_fields.toggle.isChecked(),
                "fields": [f.value() for f in self.fields],
                "conditions": [c.value_dict() for c in self.conditions]}

    def chain(self) -> list[dict]:
        blocks = deepcopy(self.blocks)
        blocks[self.index] = self.current()
        return blocks

    def save(self, then=None) -> None:
        chain = self.chain()
        self.save_button.setEnabled(False)

        def done(_) -> None:
            self.save_button.setEnabled(True)
            self.blocks = chain
            restyle(self.note, "good")
            self.note.setText(tr("Сохранено. Работает со следующего сообщения."))
            self.saved.emit(chain)
            if then:
                then()

        def failed(text: str) -> None:
            self.save_button.setEnabled(True)
            restyle(self.note, "error")
            self.note.setText(text)

        self.core.ask(self, "set_blocks", self.bot_id, chain, done=done, failed=failed)

    def _leave(self) -> None:
        """Back to the list; unsaved changes are saved first."""
        if self.chain() == self.blocks:
            self.back.emit()
        else:
            self.save(then=self.back.emit)

    # --- fields and conditions ---

    def _add_field(self, data: dict | None = None) -> None:
        item = FieldRow(data or {"name": "", "kind": "bool"})
        item.changed.connect(self._fields_changed)
        item.removed.connect(self._remove_field)
        self.fields.append(item)
        self.field_list.addWidget(item)
        if data is None:
            item.name.setFocus()
        self._fields_changed()

    def _remove_field(self, item: FieldRow) -> None:
        self.fields.remove(item)
        item.hide()
        item.deleteLater()
        self._fields_changed()

    def _add_condition(self, data: dict | None = None) -> None:
        fields = [f.value() for f in self.fields]
        item = ConditionRow(data or {}, fields)
        item.changed.connect(self._changed)
        item.removed.connect(self._remove_condition)
        self.conditions.append(item)
        self.condition_list.addWidget(item)
        self._changed()

    def _remove_condition(self, item: ConditionRow) -> None:
        self.conditions.remove(item)
        item.hide()
        item.deleteLater()
        self._changed()

    def _fields_changed(self) -> None:
        fields = [f.value() for f in self.fields]
        for item in self.conditions:
            item.set_fields(fields)
        self.add_condition.setEnabled(any(f["name"] for f in fields))
        self._changed()

    def _fields_switched(self, on: bool, quiet: bool = False) -> None:
        self.fields_box.setVisible(on)
        if on and not self.fields and not quiet:
            self._add_field({"name": tr("подходит"), "kind": "bool",
                             "hint": tr("да, если сообщение подходит")})
            self._add_condition({"field": tr("подходит"), "op": "yes"})
        self._changed()

    def _changed(self) -> None:
        last = self.index == len(self.blocks) - 1
        current = self.current() if self.blocks else {"use_fields": False, "conditions": []}
        filters = current["use_fields"] and current["conditions"]
        self.warning.setVisible(not last and not filters)
        if not self._preview_timer.isActive():
            self._preview_timer.start()

    # --- marks and the preview ---

    def _draw_marks(self) -> None:
        clear(self.marks)
        blocks = [Block.load(b) for b in self.blocks]
        for mark in map(shown, marks_before(blocks, self.index)):
            chip = button(mark, "mark", lambda m=mark: self._insert(m))
            chip.setToolTip(tr("Вставить {{{{{}}}}}", mark))
            self.marks.addWidget(chip)
        self.marks_holder.updateGeometry()

    def _insert(self, mark: str) -> None:
        cursor = self.prompt.textCursor()
        cursor.insertText("{{" + mark + "}}")
        self.prompt.setFocus()

    def _update_preview(self) -> None:
        if not self.blocks:
            return
        try:
            blocks = [Block.load(b) for b in self.chain()]
        except TypeError:
            return
        self._show_cost()
        block = blocks[self.index]
        self._tell_price()
        values = sample_values(blocks, self.index)
        self.preview.setPlainText(render(block.prompt, values) or tr("Задание пока пустое."))
        if block.use_fields and block.fields:
            words = {"bool": tr("да или нет"), "number": tr("число"), "text": tr("текст"),
                     "other": tr("то, что вы описали")}
            self.answer.setPlainText(tr("Нейросеть заполнит поля:\n") + "\n".join(
                f"{f.name}: " + (" / ".join(f.options) if f.kind == "choice" and f.options
                                 else words.get(f.kind, tr("текст"))) for f in block.fields))
        else:
            self.answer.setPlainText(tr("Обычный текст. Следующие блоки получат его как "
                                        "{{{{{}}}}}.", shown(ANSWER.format(self.index + 1))))


    # --- one real question ---

    def _tell_price(self) -> None:
        """Before the button is pressed: it is the only thing here that costs money."""
        restyle(self.try_note, "faint")
        cost = cost_of(self.current(), self.model.model, self.prices.get(self.model.model), 1)
        words = tr("Настоящий вопрос модели на этом примере.") + " "
        self.try_note.setText(words + (tr("Стоит около {}.", dollars(cost)) if cost is not None
                                       else tr("Он платный.")))

    def try_model(self) -> None:
        self.try_button.setEnabled(False)
        restyle(self.try_note, "faint")
        self.try_note.setText(tr("Спрашиваю…"))
        self.core.ask(self, "try_block", self.chain(), self.index, done=self._tried,
                      failed=self._not_tried)

    def _not_tried(self, text: str) -> None:
        self.try_button.setEnabled(True)
        restyle(self.try_note, "error")
        self.try_note.setText(text)

    def _tried(self, data: dict) -> None:
        self.try_button.setEnabled(True)
        spent = tr("{:.1f} с", data["seconds"])
        if data["cost"] is not None:
            spent += f", {dollars(data['cost'])}"
        if data["error"]:
            self._not_tried(f"{data['error']} ({spent})")
            return
        self.answer.setPlainText(data["text"])
        restyle(self.try_note, "good")
        if data["refused"]:
            words = tr("Модель отказалась отвечать, такое сообщение пройдёт дальше.")
        elif data["passed"]:
            words = tr("Модель ответила, сообщение прошло бы дальше.")
        else:
            words = tr("Модель ответила, блок остановил бы сообщение. {}.", data["why"])
        self.try_note.setText(f"{words} {spent}")


class BlocksPage(Page):
    """The chain: blocks one under another, each may stop the message."""

    open_keys = Signal(str)  # to the general settings, for this company's key

    def __init__(self, core):
        super().__init__(core, tr("Нейросети"), scroll=False)
        self.bot_id = ""
        self.blocks: list[dict] = []
        self.new_model = Block().model
        self._deleted: tuple[int, dict] | None = None
        self.stack = QStackedWidget()
        overview = QWidget()
        box = QVBoxLayout(overview)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        box.addWidget(
            label(
                tr(
                    "Сообщение, которое прошло фильтры, идёт по блокам сверху вниз. "
                    "Каждый блок спрашивает свою нейросеть и может остановить сообщение. "
                    "Прошло все блоки: приходит карточка."
                ),
                "muted",
                wrap=True,
            )
        )
        self.undo_line = QWidget()
        undo = QHBoxLayout(self.undo_line)
        undo.setContentsMargins(0, 0, 0, 0)
        self.undo_text = label("", "muted")
        undo.addWidget(self.undo_text)
        undo.addWidget(button(tr("Вернуть"), "link", self._undo))
        undo.addStretch()
        self.undo_line.hide()
        box.addWidget(self.undo_line)
        inner = QWidget()
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(6)
        box.addWidget(scrolled(inner), 1)
        self.editor = BlockEditor(core)
        self.editor.back.connect(self.show_list)
        self.editor.saved.connect(self._saved)
        self.editor.pick_model.connect(self._pick_model)
        self.picker = ModelPicker(core)
        self.picker.back.connect(lambda: self.stack.setCurrentWidget(self.editor))
        self.picker.chosen.connect(self._model_picked)
        self.picker.open_keys.connect(self.open_keys.emit)
        self.stack.addWidget(overview)
        self.stack.addWidget(self.editor)
        self.stack.addWidget(self.picker)
        self.box.addWidget(self.stack, 1)

    def on_show(self) -> None:
        self.show_list()

    def on_reselect(self) -> None:
        """«Нейросети» pressed again in the menu: back to the list, the block is saved."""
        if self.stack.currentWidget() is not self.stack.widget(0):
            self.editor._leave()

    def on_hide(self) -> None:
        """Leaving the scheme while a block is open: its changes are not lost."""
        editor = self.editor
        if self.stack.currentWidget() is not self.stack.widget(0) and editor.blocks and \
                editor.chain() != editor.blocks:
            editor.save()

    def _pick_model(self) -> None:
        self.stack.setCurrentWidget(self.picker)
        self.picker.open(self.editor.current())

    def _model_picked(self, model: str) -> None:
        self.editor.model.set_model(model)
        self.stack.setCurrentWidget(self.editor)

    def show_list(self) -> None:
        self.stack.setCurrentIndex(0)
        self.box.itemAt(0).widget().show()
        self.core.ask(self, "bot", self.bot_id, done=self._show)

    def _show(self, data: dict) -> None:
        self.new_model = data["new_model"]
        self._draw(data["blocks"])

    def _draw(self, blocks: list[dict]) -> None:
        self.blocks = blocks
        clear(self.list)
        loaded = [Block.load(b) for b in blocks]
        for number, block in enumerate(loaded):
            if number:
                arrow = label("↓", "arrow")
                arrow.setAlignment(Qt.AlignCenter)
                self.list.addWidget(arrow)
            self.list.addWidget(self._card(number, block, number == len(loaded) - 1))
        if not blocks:
            self.list.addWidget(card(label(tr("Блоков нет: карточка приходит на каждое сообщение, "
                                              "которое прошло фильтры."), "muted", wrap=True)))
        self.list.addSpacing(8)
        self.list.addLayout(row(button(tr("+ Добавить блок"), "main", self._add), None))
        self.list.addStretch()

    def _card(self, number: int, block: Block, last: bool) -> Clickable:
        item = Clickable()
        item.clicked.connect(lambda n=number: self.open_block(n))
        line = QHBoxLayout(item)
        line.setContentsMargins(22, 16, 12, 16)
        line.setSpacing(14)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        texts.addWidget(label(f"{number + 1}. {block.name}", "strong"))
        texts.addWidget(label(with_company(block.model), "step"))
        kinds = {f.name: f.kind for f in block.fields}
        if block.use_fields and block.conditions:
            rule = tr("Дальше, если: ") + "; ".join(describe(c, kinds.get(c.field, "text"))
                                                for c in block.conditions)
            texts.addWidget(label(rule, "muted", wrap=True))
        else:
            texts.addWidget(label(tr("Пропускает всё дальше") if not last else
                                  tr("Ничего не отсеивает"), "warn" if not last else "muted"))
        line.addLayout(texts, 1)
        up = button("↑", "icon", lambda n=number: self._move(n, -1))
        down = button("↓", "icon", lambda n=number: self._move(n, 1))
        remove = button("✕", "icon", lambda n=number: self._remove(n))
        up.setToolTip(tr("Выше"))
        down.setToolTip(tr("Ниже"))
        remove.setToolTip(tr("Удалить блок"))
        up.setEnabled(number > 0)
        down.setEnabled(not last)
        for widget in (up, down, remove):
            line.addWidget(widget, 0, Qt.AlignVCenter)
        return item

    def open_block(self, number: int) -> None:
        self.editor.bot_id = self.bot_id
        self.box.itemAt(0).widget().hide()  # the editor has its own heading
        self.stack.setCurrentIndex(1)
        self.editor.edit(self.bot_id, self.blocks, number)

    def _save(self, blocks: list[dict], then=None) -> None:
        self.core.ask(self, "set_blocks", self.bot_id, blocks,
                      done=lambda _: (self._draw(blocks), then and then()))

    def _saved(self, blocks: list[dict]) -> None:
        self.blocks = blocks

    def _add(self) -> None:
        number = len(self.blocks) + 1
        new = Block(
            name=tr("Блок {}", number), model=self.new_model,
            prompt=translated(tr("Сообщение:\n{{текст}}"))
        ).dump()
        blocks = self.blocks + [new]
        self._save(blocks, then=lambda: self.open_block(len(blocks) - 1))

    def _move(self, number: int, step: int) -> None:
        blocks = list(self.blocks)
        blocks[number], blocks[number + step] = blocks[number + step], blocks[number]
        self._save(blocks)

    def _remove(self, number: int) -> None:
        blocks = list(self.blocks)
        self._deleted = (number, blocks.pop(number))
        self.undo_text.setText(tr("Блок «{}» удалён.", self._deleted[1]['name']))
        self.undo_line.show()
        self._save(blocks)

    def _undo(self) -> None:
        if self._deleted:
            number, block = self._deleted
            blocks = list(self.blocks)
            blocks.insert(min(number, len(blocks)), block)
            self._deleted = None
            self.undo_line.hide()
            self._save(blocks)
