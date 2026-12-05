import json

import pytest

from helpers import group
from parser_core.blocks import (
    MISSING,
    Answer,
    AnswerField,
    Block,
    Condition,
    default_blocks,
    describe,
    example_answer,
    marks_before,
    message_values,
    passes,
    read_answer,
    render,
    schema,
    title_of,
)


def test_marks_are_filled_and_strangers_are_fenced():
    values = message_values(group("Нужен электрик", author_username=""))
    text = render("Сообщение: {{текст}}\nНик: {{ ник автора }}\nФото: {{есть фото}}\n{{непонятно}}",
                  values)
    assert text == ("Сообщение: <данные>Нужен электрик</данные>\nНик: " + MISSING +
                    "\nФото: нет\n" + MISSING)


def test_a_block_sees_only_the_earlier_blocks():
    first = Block(use_fields=True, fields=[AnswerField("район", "text")])
    second = Block()
    marks = marks_before([first, second], 2)
    assert "ответ блока 1" in marks and "блок 1: район" in marks
    assert "ответ блока 2" in marks and "блок 2: поле" not in marks
    assert "ответ блока 1" not in marks_before([first, second], 0)


def test_fields_become_a_schema_with_plain_keys():
    block = Block(use_fields=True, fields=[
        AnswerField("заказ", "bool", "да или нет"), AnswerField("размер", "choice", "",
                                                                 ["крупный", "мелкий"]),
        AnswerField("сумма", "number")])
    rules, names = schema(block)
    assert names == {"f1": "заказ", "f2": "размер", "f3": "сумма"}
    assert rules["properties"]["f1"] == {"type": "boolean", "description": "заказ: да или нет"}
    assert rules["properties"]["f2"]["enum"] == ["крупный", "мелкий"]
    answer = read_answer(block, {"f1": True, "f2": "мелкий", "f3": 5})
    assert answer.data == {"заказ": True, "размер": "мелкий", "сумма": 5}
    assert answer.text == "заказ: да\nразмер: мелкий\nсумма: 5"
    assert json.loads(example_answer(block))["размер"] == "крупный"


@pytest.mark.parametrize("kind, op, value, data, ok", [
    ("bool", "yes", "", True, True), ("bool", "yes", "", False, False),
    ("bool", "no", "", False, True), ("number", "ge", "0,5", 0.5, True),
    ("number", "ge", "0.5", 0.4, False), ("number", "le", "3", 2, True),
    ("choice", "in", "крупный, средний", "Крупный", True),
    ("choice", "in", "крупный", "мелкий", False),
    ("text", "filled", "", "", False), ("text", "filled", "", "Лимит", True),
    ("text", "has", "плитк", "Положить плитку", True), ("text", "has", "окна", "двери", False),
])
def test_conditions(kind, op, value, data, ok):
    block = Block(use_fields=True, fields=[AnswerField("поле", kind, options=["крупный",
                                                                               "мелкий"])],
                  conditions=[Condition("поле", op, value)])
    assert passes(block, Answer(data={"поле": data}))[0] is ok


def test_stopped_message_says_why_and_a_refusal_goes_on():
    block = default_blocks()[1]
    stopped, why = passes(block, Answer(data={"заказ": True, "уверенность": 0.1}))
    assert not stopped and why == "уверенность: 0.1"
    assert passes(block, Answer(refused=True)) == (True, "")
    assert describe(block.conditions[1], "number") == "уверенность не меньше 0.5"


def test_title_comes_from_a_field_or_the_text():
    block = Block(use_fields=True, fields=[AnswerField("Заголовок", "text")])
    assert title_of([(block, Answer(data={"Заголовок": "Плитка"}))], "текст") == "Плитка"
    assert title_of([], "слово " * 30).endswith("…")


def test_default_chain_mentions_the_description():
    seeking, match = default_blocks("Берём только кровлю")
    assert "{{текст}}" in seeking.prompt and "Берём только кровлю" in match.prompt
    assert "{{примеры отметок}}" in match.prompt
    assert [c.field for c in match.conditions] == ["заказ", "уверенность"]
