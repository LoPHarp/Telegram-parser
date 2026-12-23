import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton

from app import theme
from app.core import Core
from app.demo import DemoEngine, NoAutostart, wait
from app.widgets import Elided, ago, plural, spaced
from app.window import Window
from parser_core.engine import UserError


@pytest.fixture(scope="session")
def qt():
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    return app


@pytest.fixture
def make(qt):
    cores = []

    def build(**options):
        engines = []
        core = Core(lambda emit: engines.append(DemoEngine(emit, **options)) or engines[0])
        window = Window(core, NoAutostart())
        core.start()
        cores.append(core)
        window.show()
        window.begin()
        wait(200)
        for _ in range(50):  # a busy computer needs longer
            if window.home._shown is not None or window.root.currentWidget() is window.wizard:
                break
            wait(100)
        return window, engines[0]

    yield build
    for core in cores:
        core.stop()


def test_ready_program_shows_the_bots(make):
    window, engine = make()
    assert window.root.currentWidget() is window.main
    assert window.stack.currentWidget() is window.home
    cards = window.home.cards
    assert [c.name.text() for c in cards][:2] == ["Заказы", "Крупные объекты"]
    assert [c.state.text() for c in cards] == ["Работает", "Работает", "Выключена",
                                               "Бот не подключён"]
    assert window.state.text() == "Подключено: Бригада"
    assert window.home.add.text().strip() == "Добавить схему"
    assert [n.text() for n in cards[1].numbers] == [spaced(1204), "2", spaced(1_204_517)]


def test_scheme_is_switched_on_its_card(make):
    window, engine = make()
    card = window.home.cards[2]
    card.toggle.click()
    wait(300)
    assert engine.bots[2]["active"]
    assert window.stack.currentWidget() is window.home  # the switch does not open the scheme
    assert window.home.cards[2].state.text() == "Работает"


def test_scheme_takes_the_telegram_bot_of_another(make):
    window, engine = make()
    window.open_bot("d", 5)
    wait(250)
    settings = window.bot.settings
    assert not settings.shared.isHidden() and settings.shared.count() == 2
    assert "«Заказы»" in settings.shared.itemText(1)
    settings.shared.activated.emit(1)
    wait(300)
    assert engine.bots[3]["has_bot"]
    assert settings.destination.text().startswith("Сейчас: @demo_orders_bot")
    assert settings.shared.isHidden()


def test_every_status_is_shown_at_the_top(make):
    window, engine = make()
    for status in ("working", "idle", "connecting", "offline", "login_lost", "setup"):
        engine.status = status
        window._refresh_status()
        wait(60)
        assert window.state.text()
    engine.status = "login_lost"
    window._refresh_status()
    wait(60)
    window.state.click()
    wait(200)
    assert window.stack.currentWidget() is window.settings
    assert window.settings.step is window.settings.steps["account"]


def test_general_problem_is_shown_in_words(make):
    window, engine = make()
    engine.problem = "Ключ не подходит"
    window._refresh_status()
    wait(60)
    assert window.problem.text() == "Ключ не подходит" and not window.problem.isHidden()


def test_new_bot_is_created_and_connected(make):
    window, engine = make()
    window.home.add.click()
    assert window.stack.currentWidget() is window.new_bot
    window.new_bot.make.click()
    wait(100)
    assert "название" in window.new_bot.error.text()
    window.new_bot.name.setText("Сантехника")
    window.new_bot.make.click()
    wait(200)
    assert window.stack.currentWidget() is window.bot
    assert window.bot.title.text() == "Сантехника"
    step = window.bot.settings.step
    assert not step.isHidden() and step.bot_id == engine.bots[-1]["id"]
    step.connect_bot("1:x")
    wait(500)
    step.yes.click()
    wait(200)
    assert step.isHidden() and engine.bots[-1]["has_bot"]


def test_bot_chats_search_and_switch(make):
    window, engine = make()
    window.home.cards[0].clicked.emit()
    wait(150)
    chats = window.bot.chats.list
    chats.search.setText("барах")
    visible = [line for _, line in chats.rows if not line.isHidden()]
    assert [line.title.text() for line in visible] == ["Барахолка"]
    visible[0].toggle.click()
    wait(100)
    assert 5 in engine.bots[0]["chat_ids"] and 5 not in engine.bots[1]["chat_ids"]
    assert chats.count.text() == "Слушаю 5 чатов"


def test_topics_of_a_group_are_chosen(make):
    window, engine = make()
    window.open_bot("a", 0)
    wait(200)
    [line] = [line for title, line in window.bot.chats.list.rows if title == "бригада"]
    topics = line.topics
    assert not topics.isHidden() and topics.all.isChecked()
    topics.chips[9].click()
    wait(150)
    assert engine.bots[0]["topics"] == {"7": [9]} and not topics.all.isChecked()
    topics.all.click()
    wait(150)
    assert engine.bots[0]["topics"] == {}


def test_bot_written_to_in_a_topic(make):
    window, engine = make()
    window.open_bot("d", 5)
    window.bot.settings.start_connecting()
    step = window.bot.settings.step
    step.connect_bot("1:x")
    wait(500)
    assert "«Бригада», тема «Заказы»" in step.found.text()


def test_failed_switch_goes_back(make):
    window, engine = make()

    async def broken(bot_id, number, on):
        raise UserError("нет связи")

    engine.set_chat = broken
    window.open_bot("a")
    wait(150)
    line = window.bot.chats.list.rows[0][1]
    line.toggle.click()
    wait(150)
    assert line.toggle.isChecked()


def test_journal_filters_and_fixes(make):
    window, engine = make()
    window.open_bot("a", 4)
    wait(200)
    journal = window.bot.journal
    assert journal.list.indexOf(journal.more) == 6
    assert journal.total.text() == "6 сообщений всего"
    journal.open("orders")
    assert journal.total.text() == "3 заказа"
    journal.open("dropped")
    assert journal.total.text() == "3 отсеяно"
    wait(200)
    entries = [journal.list.itemAt(i).widget() for i in range(3)]
    assert not entries[1].more.isHidden()  # the long advertisement can be opened
    entries[1].more.click()
    assert not entries[1].full.isHidden()
    entries[0].fix.click()
    wait(100)
    assert "это был заказ" in entries[0].reason.text()


def test_filters_and_words_are_edited(make):
    window, engine = make()
    window.open_bot("b", 1)
    wait(150)
    filters = window.bot.filters
    filters.search.field.setText("  Камин ")
    filters.search.add()
    filters.search.remove("ремонт")
    filters.ignore.field.setText("Сдам  квартиру")
    filters.ignore.add()
    filters.switch.toggle.click()
    filters.ads.toggle.click()
    filters.length.setValue(25)
    wait(900)
    bot = engine.bots[1]
    assert "камин" in bot["keywords"] and "ремонт" not in bot["keywords"]
    assert bot["keywords_enabled"] and not bot["ad_check"] and bot["min_length"] == 25
    assert bot["stop_words"][0] == "сдам квартиру"
    assert engine.bots[0]["min_length"] == 10  # the other bot keeps its own


def test_bot_settings_are_saved(make):
    window, engine = make()
    window.open_bot("a", 5)
    wait(150)
    settings = window.bot.settings
    settings.name.setText("Главный")
    settings._rename()
    settings.hours.setValue(48)
    settings.active.toggle.click()
    wait(900)
    bot = engine.bots[0]
    assert (bot["name"], bot["catch_up_hours"], bot["active"]) == ("Главный", 48, False)
    assert window.bot.title.text() == "Главный"


def test_bot_is_deleted_after_asking(make):
    window, engine = make()
    window.open_bot("c", 5)
    wait(150)
    settings = window.bot.settings
    settings.delete.click()
    assert not settings.yes.isHidden() and len(engine.bots) == 4
    settings.yes.click()
    wait(250)
    assert [b["id"] for b in engine.bots] == ["a", "b", "d"]
    assert window.stack.currentWidget() is window.home


def test_chain_of_blocks_is_shown_and_reordered(make):
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    page = window.bot.blocks
    assert [b["name"] for b in page.blocks] == ["Ищет исполнителя?", "Подходит ли заказ"]
    page._move(0, 1)
    wait(200)
    assert [b["name"] for b in engine.bots[0]["blocks"]] == ["Подходит ли заказ",
                                                            "Ищет исполнителя?"]
    page._remove(0)
    wait(200)
    assert len(engine.bots[0]["blocks"]) == 1 and not page.undo_line.isHidden()
    page._undo()
    wait(200)
    assert engine.bots[0]["blocks"][0]["name"] == "Подходит ли заказ"


def test_block_is_edited_with_a_preview(make):
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    page = window.bot.blocks
    page.open_block(1)
    editor = page.editor
    assert page.stack.currentWidget() is editor and editor.warning.isHidden()
    wait(250)
    assert "<данные>Добрый день! Купили квартиру" in editor.preview.toPlainText()
    assert "размер: крупный / мелкий" in editor.answer.toPlainText()
    marks = [editor.marks.itemAt(i).widget().text() for i in range(editor.marks.count())]
    assert "блок 1: ищет исполнителя" in marks and "ответ блока 2" not in marks
    editor.prompt.setPlainText("Ник: ")
    editor.prompt.moveCursor(editor.prompt.textCursor().MoveOperation.End)
    editor._insert("ник автора")
    wait(250)
    assert editor.prompt.toPlainText() == "Ник: {{ник автора}}"
    assert editor.preview.toPlainText() == "Ник: <данные>@anna_k</данные>"
    editor.model.set_model("claude-opus-5-5")
    editor.save()
    wait(200)
    saved = engine.bots[0]["blocks"][1]
    assert saved["model"] == "claude-opus-5-5" and saved["prompt"] == "Ник: {{ник автора}}"
    assert "Сохранено" in editor.note.text()


def test_menu_item_brings_back_the_list_of_blocks(make):
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    page = window.bot.blocks
    page.open_block(0)
    page.editor.name.setText("Ищет мастера?")
    window.bot.nav.button(2).click()  # «Нейросети» in the menu again
    wait(250)
    assert page.stack.currentIndex() == 0
    assert engine.bots[0]["blocks"][0]["name"] == "Ищет мастера?"


def test_new_block_and_its_fields_and_conditions(make):
    window, engine = make()
    window.open_bot("b", 2)
    wait(200)
    page = window.bot.blocks
    page._add()
    wait(300)
    editor = page.editor
    assert editor.index == 2 and editor.name.text() == "Блок 3"
    assert editor.warning.isHidden()  # the last block may let everything through
    editor.use_fields.toggle.click()
    assert [f.value()["name"] for f in editor.fields] == ["подходит"]
    assert editor.conditions[0].value_dict() == {"field": "подходит", "op": "yes", "value": ""}
    editor._add_field({"name": "сумма", "kind": "number", "hint": "в евро"})
    editor._add_condition({"field": "сумма", "op": "ge", "value": "500"})
    assert not editor.conditions[1].value.isHidden()
    editor._leave()  # going back saves
    wait(250)
    block = engine.bots[1]["blocks"][2]
    assert block["use_fields"] and [f["name"] for f in block["fields"]] == ["подходит", "сумма"]
    assert block["conditions"][1] == {"field": "сумма", "op": "ge", "value": "500"}
    assert page.stack.currentIndex() == 0


def test_unfinished_block_is_not_saved(make):
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    page = window.bot.blocks
    page.open_block(0)
    page.editor.prompt.setPlainText("  ")
    page.editor._leave()
    wait(200)
    assert "напишите задание" in page.editor.note.text()
    assert page.stack.currentWidget() is page.editor  # stays, nothing is lost


def test_warning_for_a_block_that_filters_nothing(make):
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    page = window.bot.blocks
    page.open_block(0)
    editor = page.editor
    editor.use_fields.toggle.click()  # off: the first block stops filtering
    assert not editor.warning.isHidden()


def test_card_text_and_switches(make):
    window, engine = make()
    window.open_bot("a", 3)
    wait(250)
    page = window.bot.card
    preview = [w.text() for w in page.preview.findChildren(QLabel)]
    assert any("Реновация квартиры" in text for text in preview)
    assert any("Не заказ" == text for text in preview)
    page.buttons.toggle.click()
    page.files.toggle.click()
    wait(200)
    card = engine.bots[0]["card"]
    assert not card["buttons"] and card["files"]
    texts = [w.text() for w in page.preview.findChildren(QLabel)]
    assert "Не заказ" not in texts and any("Файл" in t for t in texts)
    page.template.setPlainText("Район: ")
    page.template.moveCursor(page.template.textCursor().MoveOperation.End)
    marks = [page.marks.itemAt(i).widget().text() for i in range(page.marks.count())]
    assert "блок 2: район" in marks and "примеры отметок" not in marks
    page._insert("{{блок 2: район}}")
    page.template.selectAll()
    page._make_bold()
    page.save()
    wait(200)
    assert engine.bots[0]["card"]["template"] == "**Район: {{блок 2: район}}**"
    assert "Сохранено" in page.note.text()


def test_card_text_is_saved_when_leaving(make):
    window, engine = make()
    window.open_bot("b", 3)
    wait(250)
    window.bot.card.template.setPlainText("{{текст}}")
    window.open_home()
    wait(200)
    assert engine.bots[1]["card"]["template"] == "{{текст}}"


def test_last_days_are_checked_again_after_seeing_the_price(make):
    window, engine = make()
    window.open_bot("a", 5)
    wait(200)
    settings = window.bot.settings
    assert settings.start.isHidden()
    settings.days.setValue(3)
    settings.find_button.click()
    wait(200)
    assert f"{spaced(1284)} сообщения в 3 чатах" in settings.found.text()
    assert "$0.38" in settings.found.text() and not settings.start.isHidden()
    settings.start.click()
    wait(600)
    assert settings.found.text() == "Готово: проверено 3, прислано 1 карточка."
    assert settings.start.isHidden() and settings.find_button.isEnabled()


def test_gear_opens_general_settings(make):
    window, engine = make()
    window.gear.click()
    assert window.stack.currentWidget() is window.settings
    wait(150)
    assert window.settings.values["black"].text() == "2 человека"
    window.settings.open("black")
    wait(150)
    window.settings.black_list.itemAt(0).widget().findChildren(type(window.gear))[0].click()
    wait(150)
    assert len(engine.values["blacklist"]) == 1


def test_wizard_goes_through_all_steps(make):
    window, engine = make(ready=False)
    wizard = window.wizard
    assert window.root.currentWidget() is wizard and wizard.number == 0
    wizard._step().done.emit()
    wizard._step().save()  # api
    wait(150)
    assert wizard.steps[wizard.number][0] == "login"
    wait(150)
    engine.emit("login_done")
    wait(250)
    wizard._step().key.setText("k")
    wizard._step().save()
    wait(150)
    assert wizard.steps[wizard.number][0] == "newbot"
    wizard._step().name.setText("Заказы")
    wizard._step().save()
    wait(200)
    assert wizard.steps[wizard.number][0] == "bot"
    new_id = engine.bots[-1]["id"]
    assert wizard._step().bot_id == new_id
    wizard._step().connect_bot("1:x")
    wait(500)
    wizard._step().yes.click()
    wait(200)
    assert wizard.steps[wizard.number][0] == "chats" and wizard._step().list.bot_id == new_id
    wait(200)
    wizard._step().list.rows[0][1].toggle.click()
    wait(100)
    wizard._step().next.click()
    assert wizard.steps[wizard.number][0] == "finish"
    wizard._step()._finish()
    wait(150)
    assert window.root.currentWidget() is window.main


def test_wizard_resumes_where_it_stopped(make):
    window, _ = make()
    window._open_wizard({"api": True, "login": True, "key": False, "bot": True})
    assert window.wizard.steps[window.wizard.number][0] == "key"
    window.wizard._step().done.emit()  # an existing bot is set up on its own screen
    assert window.wizard.steps[window.wizard.number][0] == "finish"
    window._open_wizard({"api": True, "login": True, "key": True, "bot": False})
    assert window.wizard.steps[window.wizard.number][0] == "newbot"


def test_secrets_do_not_stay_on_the_screen(make):
    window, _ = make()
    window.open_settings("key")
    window.settings._start_step("key")
    step = window.settings.steps["key"]
    step.key.setText("sk-secret")
    window.open_home()
    assert step.key.text() == "" and step.key.echoMode() == step.key.EchoMode.Password


def test_bot_token_does_not_stay_on_the_screen(make):
    window, _ = make()
    window.open_bot("d", 5)
    window.bot.settings.start_connecting()
    window.bot.settings.step.token.setText("123:secret")
    window.open_home()
    assert window.bot.settings.step.token.text() == ""


def test_text_is_cut_to_lines(qt):
    text = Elided("слово " * 100, "text", 2)
    text.resize(200, 50)
    text.show()
    wait(50)
    assert text.cut and text.text().endswith("…")


def test_small_texts():
    assert [plural(n, "чат", "чата", "чатов") for n in (1, 2, 5, 11, 21, 112)] == \
        ["чат", "чата", "чатов", "чатов", "чат", "чатов"]
    now = time.time()
    assert ago(now - 60, now) == "1 минуту назад" and ago(now - 7300, now) == "2 часа назад"
    assert spaced(1284) == "1 284"


START = """
import sys
sys.frozen = True  # as the built program: nothing is copied from the project
import parser_core.engine as engine
class NoSecrets(dict):
    set = dict.__setitem__
engine.Secrets = NoSecrets
import parser_core.account
parser_core.account.LOCK_PORT = {port}
from PySide6.QtCore import QTimer
import app.__main__ as program
program.NAME = "TelegramParserTest{port}"
from PySide6.QtWidgets import QApplication
style = program.theme.apply
def apply(app):
    style(app)
    def leave():  # as «Выйти» in the tray menu
        [window] = [w for w in app.topLevelWidgets() if hasattr(w, "wizard")]
        assert window.isVisible() and window.root.currentWidget() is window.wizard
        window.quit.emit()
    QTimer.singleShot(2500, leave)
program.theme.apply = apply
sys.exit(program.main())
"""


@pytest.mark.skipif(sys.platform == "win32", reason="uses XDG_DATA_HOME")
def test_program_starts_empty_and_leaves(tmp_path):
    """The real start, with empty settings and no saved secrets: nothing goes to the network."""
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    environment = os.environ | {"XDG_DATA_HOME": str(tmp_path), "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run([sys.executable, "-c", START.format(port=port)], text=True, timeout=40,
                            cwd=Path(__file__).parent.parent, env=environment, capture_output=True)
    assert result.returncode == 0, result.stderr
    folder = tmp_path / "TelegramParser"
    assert (folder / "state.db").exists() and (folder / "app.log").read_text() == ""


def test_cross_without_tray_quits(make):
    """With no place near the clock to hide in, the cross must end the program, not hang."""
    window, _ = make()
    assert window.tray is None
    asked = []
    window.quit.connect(lambda: asked.append(True))
    window.close()
    assert asked == [True]


def test_each_scheme_has_its_own_recheck_settings(make):
    window, engine = make()
    window.open_bot("a", 5)
    wait(200)
    page = window.bot.settings
    assert not page.again.toggle.isChecked()
    assert (page.minutes.value(), page.count.value()) == (5, 5)
    page.again.toggle.toggle()
    page.minutes.setValue(12)
    page.count.setValue(3)
    window.open_bot("b", 5)  # another scheme is opened before the numbers are saved
    wait(900)
    first, second = engine.bots[:2]
    assert (first["recheck_changes"], first["splice_max_seconds"],
            first["splice_max_messages"]) == (True, 720, 3)
    assert (second["recheck_changes"], second["splice_max_seconds"],
            second["splice_max_messages"]) == (False, 300, 5)
    assert not page.again.toggle.isChecked()
    assert (page.minutes.value(), page.count.value()) == (5, 5)


# the demo, but it says when its window is up and Ctrl+C is being listened for
DEMO = """
import sys
from PySide6.QtCore import QTimer
from app import demo, system
listen = system.quit_on_ctrl_c
def listen_and_tell(leave):
    QTimer.singleShot(0, lambda: print("ready", flush=True))
    return listen(leave)
system.quit_on_ctrl_c = listen_and_tell
sys.exit(demo.main())
"""


@pytest.mark.skipif(sys.platform == "win32", reason="Ctrl+C is a terminal thing")
def test_ctrl_c_closes_the_demo():
    import signal
    import threading

    environment = os.environ | {"QT_QPA_PLATFORM": "offscreen"}
    demo = subprocess.Popen([sys.executable, "-c", DEMO], cwd=Path(__file__).parent.parent,
                            env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    stuck = threading.Timer(60, demo.kill)  # a slow computer may need a while to start it
    stuck.start()
    try:
        assert demo.stdout.readline() == "ready\n", demo.stderr.read()
        demo.send_signal(signal.SIGINT)
        _, errors = demo.communicate()
    finally:
        stuck.cancel()
        demo.kill()
    assert demo.returncode == 0, errors


def test_mouse_wheel_does_not_change_a_dropdown_while_scrolling(make):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    window.bot.blocks.open_block(0)
    wait(200)
    op = window.bot.blocks.editor.conditions[0].op
    before = op.currentData()
    event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(op, event)
    assert op.currentData() == before == "yes"


def test_statistics_show_models_and_calls_by_time(make):
    window, engine = make()
    window.stats_button.click()
    wait(400)
    page = window.stats
    assert window.stack.currentWidget() is page
    texts = [w.text() for w in page.findChildren(QLabel) if w.isVisible()]
    assert "Haiku 5.5" in texts and "GPT-6.1 Terra" in texts
    assert any(t.startswith("Потрачено: $") for t in texts)
    # rechecks are off in every scheme: nothing is told about them, only what changed
    assert any(t.startswith("Изменено сообщений") for t in texts)
    assert not any("овторн" in t or "зря" in t for t in texts)
    chart, bars = page.chart, page.chart.bars
    assert len(bars.columns) == 7 and sum(map(bars.total, range(7))) > 0
    page.period_buttons["today"].click()
    wait(400)
    assert [c["label"] for c in bars.columns] == [str(h) for h in range(24)]
    chart.pick(12)
    wait(400)
    assert len(bars.columns) == 60 and chart.back.isVisible()
    chart.back.click()
    wait(400)
    assert len(bars.columns) == 24 and not chart.back.isVisible()
    page.period_buttons["all"].click()
    wait(300)
    assert page.period == "all"


def test_statistics_tell_about_rechecks_when_they_are_on(make):
    window, engine = make()
    window.stats_button.click()
    wait(400)
    page = window.stats
    page.show_data(page.data | {"recheck_on": True})
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert any("Расход на эту модель вырос" in t for t in texts)
    assert any(t.startswith("Повторных проверок после правок") for t in texts)


def test_columns_answer_to_the_pointer_and_the_keys(make):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest

    from app.charts import Columns

    make()
    bars, picked = Columns(), []
    bars.picked.connect(picked.append)
    bars.show_columns([{"label": str(h), "title": f"{h}:00", "values": {"m": h},
                        "lines": [("#ffffff", f"m: {h}")], "total": f"Всего: {h}"}
                       for h in range(24)], [("m", "#ffffff")], str, True, True, False)
    for width in (700, 1100):
        bars.resize(width, 330)
        bars.show()
        slot = bars._plot().width() / 24
        for h in (0, 7, 23):  # an empty place above a low column counts too
            place = QPointF(bars._plot().left() + (h + 0.5) * slot, 40)
            QApplication.sendEvent(bars, QMouseEvent(
                QEvent.MouseMove, place, place, Qt.NoButton, Qt.NoButton, Qt.NoModifier))
            assert bars.current == h
            bars.grab()
    QTest.mouseClick(bars, Qt.LeftButton, Qt.NoModifier, bars.rect().center())
    assert picked and picked[-1] in (11, 12, 13)
    bars._set_current(4)
    QTest.keyClick(bars, Qt.Key_Right)
    QTest.keyClick(bars, Qt.Key_Return)
    assert picked[-1] == 5
    bars._set_current(0)
    QTest.keyClick(bars, Qt.Key_Return)  # nothing happened in that hour
    assert picked[-1] == 5


def test_axis_values_are_round():
    from app.charts import nice_ticks

    assert nice_ticks(316, True) == [0, 100, 200, 300, 400]
    assert nice_ticks(1, True) == [0, 1] and nice_ticks(0, True) == [0, 1]
    for top in (2, 3, 7, 19, 1234, 98765):
        ticks = nice_ticks(top, True)
        assert ticks[-1] >= top and 2 <= len(ticks) <= 5 and all(t == int(t) for t in ticks)
    assert nice_ticks(0.037, False)[-1] == pytest.approx(0.04)


def test_cache_page_gives_advice_and_prices_are_edited(make):
    window, engine = make()
    window.stats_button.click()
    wait(300)
    window.stats.open_cache.emit()
    wait(400)
    page = window.cache
    texts = [w.text() for w in page.findChildren(QLabel) if w.isVisible()]
    assert sum(t.startswith("Совет:") for t in texts) == 2
    page.open_prices.emit()
    wait(400)
    settings = window.settings
    assert window.stack.currentWidget() is settings
    edits = [w for w in settings.sections["ai"].findChildren(QLineEdit) if w.isVisible()]
    assert edits and edits[0].text() == "0.1"  # Haiku's input price
    edits[0].setText("0,2")
    save = [b for b in settings.sections["ai"].findChildren(QPushButton)
            if b.text() == "Сохранить"][0]
    save.click()
    wait(300)
    assert engine.config.model_prices["claude-haiku-5-5"]["input"] == 0.2
    assert "сохранены" in settings.price_note.text()


def rows_of(picker):
    from app.widgets import Clickable

    return {w.model: w for w in picker.findChildren(Clickable) if w.isVisible()}


def test_model_of_another_company_is_chosen(make):
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    page = window.bot.blocks
    page.open_block(1)
    wait(200)
    editor, picker = page.editor, page.picker
    assert "GPT-6.1 Terra" in editor.model.name.text() and "≈ $" in editor.model.price.text()
    assert editor.cache_box.isHidden()  # only Claude's cache is chosen here
    editor.model.clicked.emit()
    wait(250)
    assert page.stack.currentWidget() is picker
    assert "claude-haiku-5-5" in rows_of(picker) and "xai:grok-4.7" in rows_of(picker)
    picker.search.setText("gemini lite")
    wait(100)
    assert set(rows_of(picker)) == {"google:gemini-3.1-flash-lite", "google:gemini-3.5-flash-lite"}
    rows_of(picker)["google:gemini-3.5-flash-lite"].clicked.emit()
    assert page.stack.currentWidget() is editor
    assert editor.model.model == "google:gemini-3.5-flash-lite"
    editor.save()
    wait(200)
    assert engine.bots[0]["blocks"][1]["model"] == "google:gemini-3.5-flash-lite"
    editor.model.set_model("claude-haiku-5-5")
    assert not editor.cache_box.isHidden()


def test_model_without_a_key_leads_to_the_key(make):
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    page = window.bot.blocks
    page.open_block(1)
    wait(150)
    page.editor.model.clicked.emit()
    wait(250)
    rows_of(page.picker)["deepseek:deepseek-flash"].clicked.emit()
    wait(300)
    settings = window.settings
    assert window.stack.currentWidget() is settings and settings.key_form.isVisible()
    step = settings.steps["key"]
    assert settings.key_title.text() == "DeepSeek" and step.company.id == "deepseek"
    step.key.setText("secret")
    step.save()
    wait(300)
    assert engine.secrets["deepseek_api_key"] == "secret" and step.key.text() == ""
    assert "DeepSeek" in settings.key_note.text() and settings.key_list.isVisible()


def test_model_is_tried_on_a_click_and_the_price_is_told_before(make):
    window, engine = make()
    window.open_bot("a", 2)
    wait(200)
    editor = window.bot.blocks.editor
    window.bot.blocks.open_block(1)
    wait(300)
    assert "Стоит около $0.00" in editor.try_note.text()
    editor.try_button.click()
    assert not editor.try_button.isEnabled()  # one click, one paid question
    wait(1100)
    assert "Реновация квартиры" in editor.answer.toPlainText()
    assert "прошло бы дальше" in editor.try_note.text() and editor.try_button.isEnabled()


def test_wizard_takes_a_key_of_any_company(make):
    window, engine = make(ready=False)
    step = dict(window.wizard.steps)["key"]
    assert step.company.id == "anthropic"
    step.chips["google"].click()
    assert "бесплатном тарифе" in step.about.text() and "Gemini" in step.site.text()
    step.key.setText("g")
    step.save()
    wait(200)
    assert engine.secrets["google_api_key"] == "g"


def test_refused_wakefulness_is_told(make):
    window, engine = make()
    window._keep_awake = lambda on: False
    window._apply_awake()
    assert not window.settings.awake_note.isHidden()
    window._set_awake(False)
    assert window.settings.awake_note.isHidden()
