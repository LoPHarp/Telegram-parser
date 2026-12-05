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


def test_ready_program_opens_the_main_screen(make):
    window, engine = make()
    assert window.root.currentWidget() is window.main
    assert window.home.title.text() == "Работает"
    assert window.home.numbers["sent"].text() == "8"


def test_pause_button(make):
    window, engine = make()
    window.home.main.click()
    wait(600)
    assert engine.status == "paused" and window.home.title.text() == "Пауза"
    window.home.main.click()
    wait(600)
    assert window.home.title.text() == "Работает"


def test_every_status_has_a_screen(make):
    window, engine = make()
    for status in ("working", "paused", "connecting", "offline", "login_lost", "setup"):
        engine.status = status
        window.home.refresh()
        wait(60)
        assert window.home.title.text()
    engine.status = "login_lost"
    window.home.refresh()
    wait(60)
    window.home.main.click()
    wait(200)
    assert window.settings.step is window.settings.steps["account"]


def test_problem_is_shown_in_words(make):
    window, engine = make()
    engine.problem = "Ключ не подходит"
    window.home.refresh()
    wait(60)
    assert window.home.under.text() == "Ключ не подходит"


def test_chats_search_and_switch(make):
    window, engine = make()
    window.open(1)
    wait(150)
    window.chats.list.search.setText("барах")
    visible = [line for _, line in window.chats.list.rows if not line.isHidden()]
    assert [line.title.text() for line in visible] == ["Барахолка"]
    visible[0].toggle.click()
    wait(100)
    assert engine.list[5]["on"]
    assert window.chats.list.count.text() == "Слушаю 4 чата"


def test_failed_switch_goes_back(make):
    window, engine = make()

    async def broken(number, on):
        raise UserError("нет связи")

    engine.set_chat = broken
    window.open(1)
    wait(150)
    line = window.chats.list.rows[0][1]
    line.toggle.click()
    wait(150)
    assert line.toggle.isChecked()


def test_journal_filters_and_fixes(make):
    window, engine = make()
    window.open(2)
    wait(200)
    assert window.journal.list.indexOf(window.journal.more) == 6
    window.journal.open("dropped")
    wait(200)
    entries = [window.journal.list.itemAt(i).widget() for i in range(3)]
    assert not entries[1].more.isHidden()  # the long advertisement can be opened
    entries[1].more.click()
    assert not entries[1].full.isHidden()
    entries[0].fix.click()
    wait(100)
    assert "это был заказ" in entries[0].reason.text()


def test_words_are_edited(make):
    window, engine = make()
    window.open(3)
    wait(150)
    window.words.search.field.setText("  Камин ")
    window.words.search.add()
    window.words.search.remove("ремонт")
    window.words.ignore.field.setText("Сдам  квартиру")
    window.words.ignore.add()
    window.words.switch.toggle.click()
    wait(150)
    assert "камин" in engine.values["keywords"] and "ремонт" not in engine.values["keywords"]
    assert engine.values["keywords_enabled"]
    assert engine.values["stop_words"][0] == "сдам квартиру"


def test_settings_are_saved(make):
    window, engine = make()
    window.open(4)
    window.settings.open("crew")
    wait(150)
    window.settings.crew_text.setPlainText("Берём всё")
    window.settings._save_crew()
    window.settings.open("missed")
    wait(150)
    window.settings.missed_hours.setValue(48)
    window.settings.open("black")
    wait(900)
    assert engine.values["crew_description"] == "Берём всё"
    assert engine.values["catch_up_hours"] == 48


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
    assert wizard.steps[wizard.number][0] == "chats" and wizard._step().next.isEnabled()
    wizard._step().next.click()
    wizard._step().connect_bot("1:x")
    wait(500)
    wizard._step().yes.click()
    wait(150)
    wizard._step().key.setText("k")
    wizard._step().save()
    wait(150)
    assert wizard.steps[wizard.number][0] == "finish"
    wizard._step()._finish()
    wait(150)
    assert window.root.currentWidget() is window.main


def test_wizard_resumes_where_it_stopped(make):
    window, _ = make()
    window._open_wizard({"api": True, "login": True, "chats": True, "bot": False, "key": False})
    assert window.wizard.steps[window.wizard.number][0] == "bot"


def test_secrets_do_not_stay_on_the_screen(make):
    window, _ = make()
    window.open(4)
    window.settings.open("key")
    window.settings._start_step("key")
    step = window.settings.steps["key"]
    step.key.setText("sk-secret")
    window.open(0)
    assert step.key.text() == "" and step.key.echoMode() == step.key.EchoMode.Password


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
