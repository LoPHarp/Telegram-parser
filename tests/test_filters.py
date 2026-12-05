import pytest

from helpers import group
from parser_core.config import Config, load_config, save_config
from parser_core.filters import Filters
from parser_core.state import State

DAY = 86400
LONG = "Нужен мастер положить плитку в ванной и туалете, центр, пишите в личку"


@pytest.fixture
def filters():
    return Filters(Config(keywords_enabled=True), State())


def reason(filters, g):
    dropped = filters.check(g)
    return dropped[0] if dropped else None


@pytest.mark.parametrize("flags", [{"is_service": True}, {"author_is_bot": True},
                                   {"outgoing": True}])
def test_service_bots_and_own_messages(filters, flags):
    assert reason(filters, group(LONG, **flags)) == "service"


def test_media_without_text_and_short_text(filters):
    assert reason(filters, group("", has_media=True)) == "no_text"
    assert reason(filters, group("привет")) == "too_short"


@pytest.mark.parametrize("text", [
    "нужен электрик", "Потекло под раковиной, кого позвать?", "Шукаю майстра на дах",
    "Looking for someone to fix our AC", "Нужен электрик, предлагаю 50 евро, звоните",
    "Кто может повесить полку?",
])
def test_orders_pass_free_stages(filters, text):
    assert reason(filters, group(text)) is None


@pytest.mark.parametrize("text", [
    "Предлагаем ремонт квартир под ключ", "Наша бригада выполняет отделку, скидки!",
    "We offer plumbing services in your city",
    "Ремонт https://a.com https://b.com https://c.com",
    "Ремонт, тел. 99 123 456 или +357 96 765432",
])
def test_ads_are_cut(filters, text):
    assert reason(filters, group(text)) == "ad_pattern"


def test_no_keywords_and_the_off_switch(filters):
    text = "Всем доброе утро, как ваши дела?"
    assert reason(filters, group(text)) == "no_keywords"
    off = Filters(Config(keywords_enabled=False), State())
    assert reason(off, group(text)) is None


def test_keywords_match_only_at_word_start(filters):
    assert not filters.has_keywords("прекрасная погода и сбиткоин")


def test_same_post_in_two_chats_gives_one_card(filters):
    assert reason(filters, group(LONG, chat=1, date=0)) is None
    assert reason(filters, group(LONG.upper() + "!!!", chat=2, date=60)) == "duplicate"


def test_duplicates_are_forgotten_after_a_day(filters):
    assert reason(filters, group(LONG, date=0)) is None
    assert reason(filters, group(LONG, date=DAY - 1, msg_id=2)) == "duplicate"
    assert reason(filters, group(LONG, date=DAY, msg_id=3)) is None


def test_short_phrase_is_a_duplicate_only_for_the_same_author(filters):
    assert reason(filters, group("нужен электрик", author="user1")) is None
    assert reason(filters, group("нужен электрик", author="user2")) is None
    assert reason(filters, group("Нужен электрик!", author="user1", msg_id=2)) == "duplicate"


def test_blacklist(filters):
    filters.state.block("user1")
    assert reason(filters, group(LONG)) == "blacklist"


def test_config_roundtrip_and_typos(tmp_path):
    path = tmp_path / "config.json"
    save_config(Config(min_length=7), path)
    assert load_config(path).min_length == 7
    path.write_text('{"min_lenght": 5}')
    with pytest.raises(ValueError, match="min_lenght"):
        load_config(path)


@pytest.mark.parametrize("text", ["Нужно зашпаклевать стену, жду цену в лс",
                                  "надо перекрасить фасад", "потрібно відшліфувати підлогу"])
def test_keywords_are_found_after_verb_prefixes(text):
    assert Filters(Config(keywords_enabled=True), State()).has_keywords(text)


def test_ignored_words_and_phrases():
    filters = Filters(Config(stop_words=["няня", "ищу работу", "кот"]), State())
    assert reason(filters, group("Нужна НЯНЯ на вечер")) == "stop_word"
    assert reason(filters, group("Ищу   работу сварщиком")) == "stop_word"
    assert reason(filters, group("Ищу мастера, есть работа на день")) is None
    assert reason(filters, group("Потерялся кот, помогите")) == "stop_word"
    assert reason(filters, group("Потёк котёл, нужен мастер")) is None
    assert Filters(Config(), State()).stop_word("что угодно") == ""
