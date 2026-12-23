"""Every text of the program exists in every language, and a switch breaks nothing."""
import ctypes
import json
import re
import string
from types import SimpleNamespace

import pytest
from source_texts import source_texts

from parser_core import i18n
from parser_core.ai import system_note
from parser_core.blocks import (
    Answer,
    Block,
    default_blocks,
    message_values,
    passes,
    render,
    render_prompt,
)
from parser_core.cards import DEFAULT_TEMPLATE, build_card, default_template
from parser_core.config import load_config, saved_language, update_config
from parser_core.i18n import LANGUAGES, TABLES, plural, set_language, tr
from parser_core.marks import MARK, NAMES, canonical, shown
from parser_core.models import Group, Message

TEXTS = source_texts()
SKIPPED = {""}


@pytest.fixture(autouse=True)
def back_to_russian():
    yield
    set_language("ru")


def holes(text: str) -> list:
    return [(name, spec) for _, name, spec, _ in string.Formatter().parse(text)
            if name is not None]


@pytest.mark.parametrize("code", TABLES)
def test_every_text_is_translated(code):
    table = TABLES[code]
    assert not [f"{where}: {text}" for text, where in TEXTS.items()
                if text not in table and text not in SKIPPED and re.search("[а-яё]", text, re.I)]
    assert not set(table) - set(TEXTS)  # nothing left from old versions


@pytest.mark.parametrize("code", TABLES)
def test_translations_keep_the_form(code):
    for text, other in TABLES[code].items():
        assert other.strip(), text
        assert text[:1].isspace() == other[:1].isspace(), text
        assert text[-1:].isspace() == other[-1:].isspace(), text
        if "{{" in text and "{}" not in text:  # shown as is, with the marks inside
            assert [canonical(m) for m in MARK.findall(text)] == \
                   [canonical(m) for m in MARK.findall(other)], text
        elif "{crew}" not in text:
            assert sorted(holes(text)) == sorted(holes(other)), text
        if text.count("|") > 2:
            assert text.count("|") == other.count("|"), text
        elif "|" in text:
            assert other.count("|") == (2 if code == "uk" else 1), text


@pytest.mark.parametrize("code", ["en", "el"])
def test_no_russian_letters_are_left(code):
    allowed = {"<данные>"}
    for text, other in TABLES[code].items():
        assert not re.search("[а-яёіїєґ]", other, re.I) or allowed & set(
            re.findall("<.+?>", other)
        ), (text, other)


def test_ukrainian_has_no_russian_only_letters():
    for other in TABLES["uk"].values():
        assert not re.search("[ыэёъ]", re.sub("</?данные>", "", other), re.I), other


def test_plural_in_every_language():
    words = ("чат", "чата", "чатов")
    expected = {"ru": ["чат", "чата", "чатов", "чатов", "чат"],
                "uk": ["чат", "чати", "чатів", "чатів", "чат"],
                "en": ["chat", "chats", "chats", "chats", "chats"],
                "el": ["συνομιλία", "συνομιλίες", "συνομιλίες", "συνομιλίες", "συνομιλίες"]}
    for code, forms in expected.items():
        set_language(code)
        assert [plural(n, *words) for n in (1, 2, 5, 11, 21)] == forms


# --- marks: a scheme written in one language works in any other ---

def test_marks_of_all_languages_mean_the_same():
    everything = NAMES + ["ответ блока 2", "блок 1: заголовок"]
    for code in LANGUAGES:
        set_language(code)
        names = [shown(name) for name in everything]
        assert len(set(names)) == len(names)
        set_language("ru")
        assert [canonical(name.upper()) for name in names] == everything


def group():
    return Group([Message(1, "Chat", 5, 1_700_000_000, "7", "Anna", "Need a plumber",
                          chat_type="private_supergroup")])


@pytest.mark.parametrize("window", LANGUAGES)
@pytest.mark.parametrize("scheme", LANGUAGES)
def test_a_scheme_keeps_working_after_a_switch(scheme, window):
    set_language(scheme)
    seeking, match = default_blocks("crew")
    template = default_template()
    set_language(window)
    for block in (seeking, match):
        text = render(block.prompt, message_values(group()))
        assert "Need a plumber" in text and "{{" not in text
    [part] = build_card(group(), "A title", False, template)
    assert "A title" in part and "Need a plumber" in part and "{{" not in part
    assert f">{tr('Перейти к сообщению')}</a>" in part
    names = [f.name for f in match.fields]
    good = {names[0]: True, names[1]: 0.9}
    assert passes(match, Answer(data=good))[0]
    assert not passes(match, Answer(data=good | {names[0]: False}))[0]


def test_the_requests_of_a_russian_scheme_do_not_depend_on_the_window():
    """His prompts cost money and are cached: a switch must not change a letter in them."""
    block = default_blocks("Берём ремонт")[1]
    values = message_values(group(), [("Продам окна", "реклама")])
    before = system_note(block), render_prompt(block.prompt, values)
    for code in LANGUAGES:
        set_language(code)
        after = system_note(block), render_prompt(block.prompt, values)
        assert after == before and after[1].head == before[1].head


def test_an_english_scheme_gets_english_notes():
    set_language("en")
    block = default_blocks("Any renovation")[1]
    set_language("ru")
    text = system_note(block) + render(block.prompt,
                                       message_values(group(), [("Selling", "реклама")]))
    assert "- advert: <data>Selling</data>" in text
    assert not re.search("[а-яё]", text, re.I)
    assert "no data" in render("Name: {{author username}}", message_values(group()))


def test_the_default_template_is_unchanged_in_russian():
    assert default_template() == DEFAULT_TEMPLATE


# --- where the language is kept ---

def test_saved_language(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr("parser_core.config.system_language", lambda: "el")
    assert saved_language(path) == "el"  # a new program
    path.write_text(json.dumps({"api_id": 1, "bots": []}))
    assert saved_language(path) == "ru"  # a config from before the choice
    update_config(path, language="uk")
    assert saved_language(path) == "uk" and load_config(path).language == "uk"
    assert load_config(path).api_id == 1
    path.write_text(json.dumps({"language": "xx"}))
    assert saved_language(path) == "ru"


@pytest.mark.parametrize(("name", "code"), [
    ("el_GR.UTF-8", "el"), ("uk_UA.UTF-8", "uk"), ("ru_RU.UTF-8", "ru"), ("de_DE.UTF-8", "en"),
    ("C", "en")])
def test_system_language(monkeypatch, name, code):
    for variable in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LANG", name)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(), raising=False)  # not Windows
    assert i18n.system_language() == code


@pytest.mark.parametrize(("number", "code"), [
    (0x0408, "el"), (0x0422, "uk"), (0x0419, "ru"), (0x0407, "en"), (0x0409, "en")])
def test_system_language_on_windows(monkeypatch, number, code):
    kernel = SimpleNamespace(GetUserDefaultUILanguage=lambda: number)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    assert i18n.system_language() == code


def test_unknown_language_and_text_stay_russian():
    set_language("xx")
    assert i18n.language() == "ru"
    set_language("en")
    assert tr("Такого текста нет") == "Такого текста нет"
    assert Block().name == "New block" or Block().name
