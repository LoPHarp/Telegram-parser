import pytest

from parser_core.config import BotConfig as Config
from parser_core.text import count_links, count_phones, stem_pattern


@pytest.mark.parametrize("text", [
    "99123456", "+357 99 123456", "99 12 34 56", "096 123 45 67", "+380 (67) 123-45-67",
    "0035799123456",
])
def test_phones_are_counted(text):
    assert count_phones(f"тел. {text}.") == 1


@pytest.mark.parametrize("text", [
    "с 10.04-22.04", "бюджет 2000 - 3500", "бюджет 1500-2000 евро", "2 000 -3 500 €",
    "01.07.2025", "цена 12 000 000", "https://t.me/c/1234567890/99123456",
])
def test_dates_and_prices_are_not_phones(text):
    assert count_phones(text) == 0


def test_links():
    assert count_links("a http://x.com b www.y.com c t.me/zzz") == 3


def test_english_keywords_do_not_match_plain_phrases():
    pattern = stem_pattern(Config().keywords)
    assert not pattern.search("a couple of questions about a car")
