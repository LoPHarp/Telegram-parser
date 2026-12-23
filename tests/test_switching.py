"""The language is changed in the open window, on any page, without a restart."""
import pytest
from PySide6.QtWidgets import QLabel, QPushButton

from app.demo import wait
from parser_core.i18n import language, set_language
from test_app import make, qt  # noqa: F401 (fixtures)

RUSSIAN = set("ыэъёЫЭЪЁ")


@pytest.fixture(autouse=True)
def back_to_russian():
    yield
    set_language("ru")


def texts(widget) -> str:
    return "\n".join(w.text() for kind in (QLabel, QPushButton)
                     for w in widget.findChildren(kind) if w.isVisibleTo(widget))


@pytest.mark.parametrize("place", ["home", "new_bot", "bot", "settings", "stats", "cache"])
def test_the_same_page_stays_open(make, place):  # noqa: F811
    set_language("en")  # for the made-up names and messages
    window, engine = make()
    if place == "bot":
        window.open_bot("b", 3)
    else:
        window._go(getattr(window, place))
    wait(200)
    for code, stats in (("el", "Στατιστικά"), ("ru", "Статистика"), ("en", "Statistics")):
        window.choose_language(code)
        wait(400)
        assert language() == code
        assert window.stack.currentWidget() is getattr(window, place)
        assert window.stats_button.text().strip() == stats
        assert window.language.text().strip() == code.upper()
        if place == "bot":
            assert window.bot.bot_id == "b" and window.bot.nav.checkedId() == 3
        if code != "ru":
            assert not RUSSIAN & set(texts(window.main)), texts(window.main)


def test_the_choice_is_saved_and_events_still_arrive(make):  # noqa: F811
    window, engine = make()
    window.choose_language("uk")
    wait(400)
    assert engine.values["language"] == "uk"
    engine.status = "offline"
    engine.emit("status", None)
    wait(400)
    assert window.state.text().startswith("Немає зв’язку")  # the rest may be shortened
    window.choose_language("uk")  # the same one: nothing to rebuild
    before = window.home
    wait(200)
    assert window.home is before


def test_the_first_run_wizard_changes_language(make):  # noqa: F811
    window, _ = make(ready=False)
    assert window.root.currentWidget() is window.wizard
    window.wizard.language.chosen.emit("en")
    wait(400)
    assert window.root.currentWidget() is window.wizard
    assert "Welcome" in texts(window.wizard)


@pytest.mark.parametrize("code", ["en", "ru", "uk", "el"])
def test_cards_fit_a_narrow_window(make, code):  # noqa: F811
    window, _ = make()
    if code != "ru":
        window.choose_language(code)
    window.resize(960, 600)
    wait(500)
    for card in window.home.cards:
        right = card.mapTo(window, card.rect().bottomRight()).x()
        assert right <= window.width() - 30
