import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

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
    window.open_bot("d", 3)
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
    assert chats.count.text() == "Слушаю 4 чата"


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
    window.open_bot("a", 2)
    wait(200)
    journal = window.bot.journal
    assert journal.list.indexOf(journal.more) == 6
    journal.open("dropped")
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
    window.open_bot("a", 3)
    wait(150)
    settings = window.bot.settings
    settings.name.setText("Главный")
    settings._rename()
    settings.crew.setPlainText("Берём всё")
    settings._save_crew()
    settings.hours.setValue(48)
    settings.active.toggle.click()
    wait(900)
    bot = engine.bots[0]
    assert (bot["name"], bot["crew_description"], bot["catch_up_hours"], bot["active"]) == \
        ("Главный", "Берём всё", 48, False)
    assert window.bot.title.text() == "Главный"


def test_bot_is_deleted_after_asking(make):
    window, engine = make()
    window.open_bot("c", 3)
    wait(150)
    settings = window.bot.settings
    settings.delete.click()
    assert not settings.yes.isHidden() and len(engine.bots) == 4
    settings.yes.click()
    wait(250)
    assert [b["id"] for b in engine.bots] == ["a", "b", "d"]
    assert window.stack.currentWidget() is window.home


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
    window.open_bot("d", 3)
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


@pytest.mark.skipif(sys.platform == "win32", reason="Ctrl+C is a terminal thing")
def test_ctrl_c_closes_the_demo():
    import signal

    environment = os.environ | {"QT_QPA_PLATFORM": "offscreen"}
    demo = subprocess.Popen([sys.executable, "-m", "app.demo"], cwd=Path(__file__).parent.parent,
                            env=environment, stderr=subprocess.PIPE, text=True)
    time.sleep(3)
    demo.send_signal(signal.SIGINT)
    assert demo.wait(timeout=10) == 0, demo.stderr.read()
