import time

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from parser_core.i18n import N_, tr

from ..widgets import Elided, Page, button, clear, flow, label, plural, restyle, scrolled, spaced

KINDS = (("all", N_("Все")), ("orders", N_("Заказы")), ("dropped", N_("Отсеянные")))


def how_many(kind: str, number: int) -> str:
    """The number under the chosen tab, in words."""
    if kind == "orders":
        return f"{spaced(number)} {plural(number, 'заказ', 'заказа', 'заказов')}"
    if kind == "dropped":
        return tr("{} отсеяно", spaced(number))
    return tr("{} {} всего", spaced(number),
              plural(number, 'сообщение', 'сообщения', 'сообщений'))


class Entry(QFrame):
    def __init__(self, page, data: dict):
        super().__init__()
        self.page, self.data = page, data
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 16, 22, 16)
        box.setSpacing(6)
        moment = time.localtime(data["date"])
        today = time.strftime("%d.%m.%Y", moment) == time.strftime("%d.%m.%Y")
        when = time.strftime("%H:%M" if today else "%d.%m, %H:%M", moment)
        who = " · ".join(filter(None, (when, data["author"], data["chat"])))
        box.addWidget(Elided(who, "muted", 1))
        self.short = Elided(data["text"] or tr("Без текста"), "text", 2)
        self.full = label(data["text"], "text", wrap=True)
        self.full.hide()
        box.addWidget(self.short)
        box.addWidget(self.full)
        self.reason = label(data["reason"], "good" if data["sent"] else "faint", wrap=True)
        self.more = button(tr("Показать целиком"), "link", self._toggle)
        self.more.setVisible("\n" in data["text"])
        self.short.cut_changed.connect(self._cut)
        line = QHBoxLayout()
        line.addWidget(self.reason, 1)
        line.addWidget(self.more)
        if data["can_correct"]:
            self.fix = button(tr("Это был заказ"), "small", self._correct)
            line.addWidget(self.fix)
        box.addLayout(line)

    def _cut(self, cut: bool) -> None:
        if self.full.isHidden():
            self.more.setVisible(cut or "\n" in self.data["text"])

    def _toggle(self) -> None:
        opened = self.full.isHidden()
        self.full.setVisible(opened)
        self.short.setVisible(not opened)
        self.more.setText(tr("Свернуть") if opened else tr("Показать целиком"))

    def _correct(self) -> None:
        self.fix.setEnabled(False)
        self.page.core.ask(self, "was_order", self.data["id"], done=self._corrected,
                           failed=self._failed)

    def _corrected(self, sent: bool) -> None:
        self.fix.hide()
        self.reason.setText(tr("Вы отметили: это был заказ. ") + (
            tr("Карточка в Telegram.") if sent else tr("Карточка придёт, когда появится связь.")))
        restyle(self.reason, "good")
        self.page.count()

    def _failed(self, text: str) -> None:
        self.fix.setEnabled(True)
        self.reason.setText(text)
        restyle(self.reason, "error")


class JournalPage(Page):
    def __init__(self, core):
        super().__init__(core, tr("Журнал"), scroll=False)
        self.bot_id = ""
        self.kind, self.last = "all", None
        self.counts: dict[str, int] = {}
        self.total = label("", "muted")
        self.total.setContentsMargins(12, 0, 0, 0)
        self.total.setToolTip(tr("Сколько сообщений схема разобрала за всё время"))
        self._count_soon = QTimer(self, singleShot=True, interval=500)
        self._count_soon.timeout.connect(self.count)
        self.group = QButtonGroup(self)
        self.tabs = {}
        for kind, name in KINDS:
            tab = button(tr(name), "tab", lambda k=kind: self.open(k))
            tab.setCheckable(True)
            self.group.addButton(tab)
            self.tabs[kind] = tab
        self.tabs["all"].setChecked(True)
        self.fresh = button(tr("Показать новые"), "link", self.reload)
        self.fresh.hide()
        self.files = button(tr("Файлы журнала"), "small", self._open_files)
        top = QHBoxLayout()
        top.addLayout(flow(*self.tabs.values(), self.total, self.fresh, spacing=6), 1)
        corner = QVBoxLayout()
        corner.setContentsMargins(0, 3, 0, 0)  # level with the tabs, which are taller
        corner.addWidget(self.files, 0, Qt.AlignTop)
        top.addLayout(corner)
        self.box.addLayout(top)
        self.problem = label("", "error", wrap=True)
        self.problem.hide()
        self.box.addWidget(self.problem)
        self.empty = label("", "muted", wrap=True)
        self.box.addWidget(self.empty)
        inner = QWidget()
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(10)
        self.area = scrolled(inner)
        self.box.addWidget(self.area, 1)
        self.more = button(tr("Показать ещё"), "", self._load_more)

    def open(self, kind: str) -> None:
        self.kind = kind
        self.tabs[kind].setChecked(True)
        self._show_count()
        self.reload()

    def on_show(self) -> None:
        self.counts = {}  # maybe another scheme's
        self.total.clear()
        self.reload()

    def on_event(self, kind: str, data) -> None:
        if kind == "decision":
            self.fresh.show()  # never moves the list under the reader's hands
            if not self._count_soon.isActive():
                self._count_soon.start()  # the number does move: it shows the work going on

    def count(self) -> None:
        def done(counts: dict, bot_id=self.bot_id) -> None:
            if bot_id == self.bot_id:
                self.counts = counts
                self._show_count()

        self.core.ask(self, "journal_counts", self.bot_id, done=done)

    def _show_count(self) -> None:
        if self.kind in self.counts:
            self.total.setText(how_many(self.kind, self.counts[self.kind]))

    def _open_files(self) -> None:
        self.files.setEnabled(False)
        self.core.ask(self, "export_now", done=self._files_ready, failed=self._files_failed)

    def _files_ready(self, folder: str) -> None:
        self.files.setEnabled(True)
        self.problem.hide()
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _files_failed(self, text: str) -> None:
        self.files.setEnabled(True)
        self.problem.setText(text)
        self.problem.show()

    def reload(self) -> None:
        self.fresh.hide()
        self.count()
        self.core.ask(self, "journal", self.bot_id, self.kind,
                      done=lambda rows, kind=self.kind: kind == self.kind and self._start(rows))

    def _start(self, rows: list[dict]) -> None:
        if self.more.parent():
            self.list.removeWidget(self.more)
        clear(self.list)
        self.list.addWidget(self.more)
        self.list.addStretch()
        self.empty.setText("" if rows else tr("Здесь пока пусто."))
        self.empty.setVisible(not rows)
        self.area.verticalScrollBar().setValue(0)
        self._add(rows)

    def _load_more(self) -> None:
        self.more.setEnabled(False)
        self.core.ask(self, "journal", self.bot_id, self.kind, self.last,
                      done=lambda rows, kind=self.kind: kind == self.kind and self._add(rows),
                      failed=lambda text: self.more.setEnabled(True))

    def _add(self, rows: list[dict]) -> None:
        for data in rows:
            self.list.insertWidget(self.list.indexOf(self.more), Entry(self, data))
            self.last = data["id"]
        self.more.setEnabled(True)
        self.more.setVisible(len(rows) >= 50)
