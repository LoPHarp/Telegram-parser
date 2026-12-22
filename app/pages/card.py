"""How a scheme's card looks in Telegram: what goes above it and its text, with a preview."""
import time
from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from parser_core.blocks import Block, marks_before
from parser_core.cards import CARD_MARKS, build_card, default_template
from parser_core.i18n import every, tr
from parser_core.marks import OWN, shown
from parser_core.models import Group, Message

from ..widgets import Flow, Page, ToggleRow, button, clear, label, restyle, row, scrolled
from .blocks import sample_values

# Telegram's dark look, so the preview resembles what arrives
TG_BACK, TG_BUBBLE, TG_TEXT, TG_LINK, TG_BUTTON = (
    "#0e1621", "#182533", "#f5f5f5", "#6ab3f3", "#22364b")


def sample_card(template: str, blocks: list[dict]) -> list[str]:
    """The card on a made-up message, with made-up answers of the scheme's blocks."""
    loaded = [Block.load(b) for b in blocks]
    values = sample_values(loaded, len(loaded))
    extra = {k: v for k, v in values.items() if k.startswith(OWN)}
    title = next(
        (v for k, v in extra.items() if k.rpartition(": ")[2] in every("заголовок") and v != "…"),
        tr("Плитка в ванной, 6 кв.м"),
    )
    message = Message(chat_id=123, chat_title=tr("Ремонт и стройка"), msg_id=456,
                      date=int(time.time()) - 300, author_id="1", author_name=tr("Анна"),
                      text=values["текст"], has_media=True, chat_type="private_supergroup",
                      author_username="anna_k")
    return build_card(Group([message]), title, False, template, extra)


def telegram_html(part: str) -> str:
    """Bot API HTML as Qt rich text: line breaks and Telegram's link colour."""
    body = part.replace("<a href=", f'<a style="color:{TG_LINK}; text-decoration:none" href=')
    return body.replace("\n", "<br>")


class TelegramPreview(QFrame):
    """A piece of a Telegram chat: pictures, the card's bubbles and its buttons."""

    def __init__(self):
        super().__init__()
        self.setStyleSheet(f"QFrame#tg {{ background: {TG_BACK}; border-radius: 12px; }}")
        self.setObjectName("tg")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 16, 16, 16)
        self.box.setSpacing(6)

    def show_card(self, parts: list[str], photos: bool, gifs: bool, files: bool,
                  buttons: bool) -> None:
        clear(self.box)
        if photos:
            self.box.addWidget(self._media(tr("🖼  Фото из сообщения"), 110))
        if gifs:
            self.box.addWidget(self._media(tr("▶  Гифка из сообщения, если есть"), 44))
        if files:
            self.box.addWidget(self._media(tr("📎  Файл из сообщения, если есть"), 44))
        for number, part in enumerate(parts):
            bubble = QLabel(telegram_html(part))
            bubble.setTextFormat(Qt.RichText)
            bubble.setWordWrap(True)
            bubble.setTextInteractionFlags(Qt.NoTextInteraction)
            bubble.setStyleSheet(f"background: {TG_BUBBLE}; color: {TG_TEXT}; font-size: 15px;"
                                 " border-radius: 12px; padding: 10px 12px;")
            self.box.addWidget(bubble)
            if number == len(parts) - 1 and buttons:
                line = QHBoxLayout()
                line.setSpacing(4)
                for text in (tr("Не заказ"), tr("Реклама")):
                    item = QLabel(text)
                    item.setAlignment(Qt.AlignCenter)
                    item.setStyleSheet(f"background: {TG_BUTTON}; color: {TG_TEXT};"
                                       " border-radius: 8px; padding: 8px; font-size: 14px;")
                    line.addWidget(item)
                self.box.addLayout(line)
        self.box.addStretch()

    @staticmethod
    def _media(text: str, height: int) -> QLabel:
        item = QLabel(text)
        item.setAlignment(Qt.AlignCenter)
        item.setFixedHeight(height)
        item.setStyleSheet("background: #23303d; color: #8fa3b5; border-radius: 12px;"
                           " font-size: 14px;")
        return item


class CardPage(Page):
    """Left: what to send and the card's text. Right: how it will look."""

    def __init__(self, core):
        super().__init__(core, tr("Карточка в Telegram"), scroll=False)
        self.bot_id = ""
        self.blocks: list[dict] = []
        self.saved_template = ""
        self._preview_timer = QTimer(self, singleShot=True, interval=150)
        self._preview_timer.timeout.connect(self._update_preview)

        split = QHBoxLayout()
        split.setSpacing(16)
        form = QWidget()
        box = QVBoxLayout(form)
        box.setContentsMargins(0, 0, 16, 20)
        box.setSpacing(12)
        box.addWidget(label(tr("Что присылать над карточкой"), "strong"))
        self.photos = ToggleRow(tr("Фото из сообщения"), tr("До пяти штук, альбомом."))
        self.gifs = ToggleRow(tr("Гифки"))
        self.files = ToggleRow(tr("Файлы"), tr("Документы до 20 МБ. Скачиваются дольше. "
                                           "Видео не качается: его открывают по ссылке."))
        self.buttons = ToggleRow(tr("Кнопки «Не заказ» и «Реклама»"),
                                 tr("По ним схема учится, а «Реклама» отправляет автора "
                                    "в чёрный список."))
        for name, item in (("photos", self.photos), ("gifs", self.gifs), ("files", self.files),
                           ("buttons", self.buttons)):
            item.changed.connect(lambda on, n=name: self._switch(n, on))
            box.addWidget(item)

        box.addSpacing(8)
        box.addWidget(label(tr("Текст карточки"), "strong"))
        box.addWidget(label(tr("Строка, в которой ничего не нашлось (нет ника, нет ссылки), "
                               "сама пропадёт. Текст между ** и ** будет жирным."), "muted",
                            wrap=True))
        self.template = QPlainTextEdit()
        self.template.setMinimumHeight(240)
        self.template.textChanged.connect(self._changed)
        box.addWidget(self.template)
        self.bold = button(tr("Ж  жирный"), "mark", self._make_bold)
        self.bold.setToolTip(tr("Сделать выделенный текст жирным"))
        box.addLayout(row(label(tr("Вставить:"), "muted"), self.bold, None))
        self.marks_holder = QWidget()
        self.marks = Flow(6)
        self.marks_holder.setLayout(self.marks)
        box.addWidget(self.marks_holder)
        self.save_button = button(tr("Сохранить"), "main", self.save)
        self.reset = button(tr("Вернуть как было"), "", self._reset)
        box.addSpacing(6)
        box.addLayout(row(self.save_button, self.reset, None))
        self.note = label("", "good", wrap=True)
        box.addWidget(self.note)
        box.addStretch()
        split.addWidget(scrolled(form), 3)

        side = QVBoxLayout()
        side.setSpacing(8)
        side.addWidget(label(tr("Так карточка придёт в Telegram"), "strong", wrap=True))
        side.addWidget(label(tr("Пример на выдуманном сообщении"), "faint"))
        self.preview = TelegramPreview()
        side.addWidget(scrolled(self.preview), 1)
        holder = QWidget()
        holder.setMinimumWidth(300)
        holder.setLayout(side)
        split.addWidget(holder, 2)
        self.box.addLayout(split, 1)

    # --- showing and saving ---

    def on_show(self) -> None:
        self.note.clear()
        self.core.ask(self, "bot", self.bot_id, done=self.show_data)

    def on_hide(self) -> None:
        """Leaving with a changed text: it is saved, not lost."""
        if self.saved_template and self.template.toPlainText() != self.saved_template:
            self.save()

    def show_data(self, data: dict) -> None:
        card, self.blocks = data["card"], data["blocks"]
        for name in ("photos", "gifs", "files", "buttons"):
            getattr(self, name).toggle.set_quietly(card[name])
        self.saved_template = card["template"]
        self.template.blockSignals(True)
        self.template.setPlainText(card["template"])
        self.template.blockSignals(False)
        self._draw_marks()
        self._update_preview()

    def _switch(self, name: str, on: bool) -> None:
        self.core.ask(self, "set_card", self.bot_id, {name: on},
                      failed=lambda text: (getattr(self, name).toggle.set_quietly(not on),
                                           self._say(text, "error")))
        self._update_preview()

    def save(self) -> None:
        text = self.template.toPlainText()

        def done(_) -> None:
            self.saved_template = text
            self._say(tr("Сохранено. Так будут выглядеть следующие карточки."), "good")

        self.core.ask(self, "set_card", self.bot_id, {"template": text}, done=done,
                      failed=lambda message: self._say(message, "error"))

    def _say(self, text: str, kind: str) -> None:
        restyle(self.note, kind)
        self.note.setText(text)

    def _reset(self) -> None:
        self.template.setPlainText(default_template())

    # --- marks and preview ---

    def _draw_marks(self) -> None:
        clear(self.marks)
        loaded = [Block.load(b) for b in self.blocks]
        answers = [m for m in marks_before(loaded, len(loaded))
                   if m.startswith(OWN)]
        for mark in CARD_MARKS + answers:
            chip = button(shown(mark), "mark", lambda m=shown(mark): self._insert("{{" + m + "}}"))
            self.marks.addWidget(chip)
        self.marks_holder.updateGeometry()

    def _insert(self, text: str) -> None:
        self.template.textCursor().insertText(text)
        self.template.setFocus()

    def _make_bold(self) -> None:
        cursor = self.template.textCursor()
        chosen = cursor.selectedText()
        cursor.insertText(f"**{chosen}**" if chosen else "****")
        if not chosen:
            cursor.movePosition(cursor.MoveOperation.Left, n=2)
            self.template.setTextCursor(cursor)
        self.template.setFocus()

    def _changed(self) -> None:
        if not self._preview_timer.isActive():
            self._preview_timer.start()

    def _update_preview(self) -> None:
        template = self.template.toPlainText()
        parts = sample_card(template or " ", self.blocks) if template.strip() else []
        self.preview.show_card(
            parts or [escape(tr("Карточка пустая: напишите, что в ней будет."))],
            self.photos.toggle.isChecked(), self.gifs.toggle.isChecked(),
            self.files.toggle.isChecked(), self.buttons.toggle.isChecked())
