"""The quiet movement in the window, and that it can be switched off."""
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent
from PySide6.QtWidgets import QStyle, QStyleOptionButton
from test_app import make, qt  # noqa: F401 (fixtures)

from app import motion, theme
from app.demo import wait


@pytest.fixture(autouse=True)
def moving():
    motion.set_enabled(True)
    yield
    motion.set_enabled(True)


def enter(widget):
    widget.enterEvent(QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))


def order(engine, bot_id="a"):
    bot = engine._find(bot_id)
    bot["sent"] += 1
    bot["read"] += 1
    engine.emit("decision", (bot_id, "sent"))


def test_an_order_flies_into_its_card_and_then_the_numbers_change(make):  # noqa: F811
    window, engine = make()
    home = window.home
    card = home.cards[0]
    order(engine)
    wait(300)
    assert [(bot, is_order) for _, bot, is_order, _ in home.backdrop.flights] == [("a", True)]
    assert card.numbers[0].text() == "128"  # it has not landed yet
    wait(2200)
    assert home.cards[0] is card  # the same card, not a new one
    assert card.numbers[0].text() == "129"
    assert card.glow > 0
    wait(2800)
    assert card.glow == 0 and not home.backdrop.flights


def test_a_wave_of_messages_does_not_fill_the_screen(make):  # noqa: F811
    window, engine = make()
    for _ in range(300):
        engine.emit("decision", ("a", "ai_dropped"))
    engine.emit("decision", ("gone", "sent"))  # a scheme that is not on the screen
    wait(200)
    assert 0 < len(window.home.backdrop.flights) <= motion.MOST_FLIGHTS


def test_nothing_is_drawn_while_the_window_is_hidden(make, monkeypatch):  # noqa: F811
    window, engine = make()
    home = window.home
    monkeypatch.setattr(window, "isActiveWindow", lambda: True)
    home.backdrop.wake()
    assert home.backdrop._timer.isActive()
    window.hide()
    assert not home.backdrop._timer.isActive()
    order(engine)
    wait(600)
    assert not home.backdrop.flights and not home.backdrop._timer.isActive()
    assert home.cards[0].numbers[0].text() == "129"  # the numbers do not wait for a flight
    window.show()
    window.open_bot("a")
    wait(600)
    assert not home.backdrop._timer.isActive()  # another page is open
    window.open_home()
    wait(600)
    assert home.backdrop._timer.isActive()


def test_everything_works_with_animations_off(make):  # noqa: F811
    window, engine = make()
    window.open_settings("account")
    wait(200)
    window.settings.moving.toggle.click()
    wait(200)
    assert engine.values["animations"] is False
    assert not motion.enabled()
    window.open_home()
    assert window.stack.currentWidget() is window.home
    assert not getattr(window.stack, "turning", None)
    order(engine)
    wait(600)
    assert not window.home.backdrop.flights and not window.home.backdrop._timer.isActive()
    assert window.home.cards[0].numbers[0].text() == "129"
    window.stats_button.click()
    wait(300)
    assert window.stats.numbers["orders"].text() == str(window.stats.data["sent"])


def test_quick_page_changes_end_on_the_last_page(make):  # noqa: F811
    window, _ = make()
    for page in (window.stats, window.home, window.settings, window.stats):
        window._go(page)
        wait(20)
    assert window.stack.currentWidget() is window.stats
    wait(700)
    assert window.stack.turning is None
    assert window.stats.pos().y() == 0
    assert not window.stack.findChildren(motion._Fading)


def test_statistics_numbers_count_up_to_the_right_value(make):  # noqa: F811
    window, _ = make()
    window.stats_button.click()
    wait(1500)
    data, numbers = window.stats.data, window.stats.numbers
    assert numbers["orders"].text() == str(data["sent"])
    assert numbers["cost"].text().startswith("$")
    window.stats.refresh()
    wait(100)
    assert numbers["orders"].text() == str(data["sent"])


def test_buttons_light_up_under_the_pointer(make):  # noqa: F811
    window, _ = make()

    def color(widget):
        image = widget.icon().pixmap(20, 20).toImage()
        return max((image.pixelColor(x, y) for x in range(image.width())
                    for y in range(image.height())), key=lambda c: c.alpha()).name()

    for item in (window.stats_button, window.language, window.gear):
        assert color(item) == theme.TEXT
        enter(item)
        assert color(item) == theme.BRONZE_HOVER
        item.leaveEvent(QEvent(QEvent.Leave))
        assert color(item) == theme.TEXT
    card = window.home.cards[0]
    enter(card)
    wait(300)
    assert card.lift == 1
    card.leaveEvent(QEvent(QEvent.Leave))
    wait(300)
    assert card.lift == 0


def test_the_first_move_of_the_mouse_is_enough(make):  # noqa: F811
    window, _ = make()

    def lit(widget):
        option = QStyleOptionButton()
        widget.initStyleOption(option)
        return bool(option.state & QStyle.State_MouseOver)

    window.open_bot("a", 0)
    for item in (window.stats_button, window.gear, window.bot.nav.button(3)):
        assert not lit(item)
        item.setAttribute(Qt.WA_UnderMouse, True)
        assert lit(item)
        item.setAttribute(Qt.WA_UnderMouse, False)
        assert not lit(item)
