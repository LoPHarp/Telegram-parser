import asyncio
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from helpers import group
from parser_core.ai import AI, AIConfigError, AIUnavailable
from parser_core.blocks import AnswerField, Block, Condition
from parser_core.config import BotConfig as Config
from parser_core.pipeline import Pipeline
from parser_core.state import State

ORDER = "Нужен мастер положить плитку в ванной"
SEEKING = {"f1": True}
VERDICT = {"f1": True, "f2": 0.9, "f3": "Плитка в ванной", "f4": "s", "f5": "плитка",
           "f6": "мелкий", "f7": "", "f8": "", "f9": ""}


def text_answer(text):
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)],
                           usage=answer({}).usage)


def answer(data, stop="end_turn"):
    return SimpleNamespace(
        stop_reason=stop,
        content=[SimpleNamespace(type="text", text=json.dumps(data))],
        usage=SimpleNamespace(input_tokens=1000, output_tokens=100,
                              cache_read_input_tokens=0, cache_creation_input_tokens=0),
    )


def status_error(code):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.APIStatusError("boom", response=httpx2.Response(code, request=request),
                                    body=None)


class FakeClient:
    """Returns the scripted answers one by one and remembers the requests."""

    def __init__(self, *script):
        self.script, self.requests = list(script), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **request):
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def run(*script, text=ORDER):
    client, state = FakeClient(*script), State()
    ai = AI(client)
    pipeline = Pipeline(Config(id="b"), state, ai, retry_delays=(0, 0))
    decision = asyncio.run(pipeline.process(group(text)))
    return decision, client, ai, state


def test_order_goes_through_both_blocks():
    decision, client, ai, state = run(answer(SEEKING), answer(VERDICT))
    assert decision.reason == "sent" and decision.detail == "Плитка в ванной"
    assert [r["model"] for r in client.requests] == ["claude-haiku-5-5", "claude-sonnet-5-6"]
    prompt = client.requests[1]["messages"][0]["content"]
    assert f"<данные>{ORDER}</данные>" in prompt and "{{" not in prompt
    assert client.requests[0]["thinking"] == {"type": "disabled"}
    assert client.requests[1]["fallbacks"] == "default"
    # Haiku: the unchanging start of its prompt is cached, the message itself is not
    head, tail = client.requests[0]["messages"][0]["content"]
    assert head["cache_control"] == {"type": "ephemeral"} and "{{" not in head["text"]
    assert ORDER in tail["text"] and "cache_control" not in tail
    assert isinstance(prompt, str)  # Sonnet: too rare to pay off by default
    assert ai.cost() > 0
    calls = state.calls()
    assert [(c["model"], c["block"], c["passed"], c["rerun"]) for c in calls] == [
        ("claude-haiku-5-5", 1, 1, ""), ("claude-sonnet-5-6", 2, 1, "")]
    assert calls[1]["cost"] == pytest.approx((1000 * 2 + 100 * 10) / 1e6)
    assert calls[0]["ttl"] == "5m" and calls[1]["ttl"] == "none"
    assert all(c["journal_id"] == decision.journal_id for c in calls)
    row = state.recent(1)[0]
    assert row["reason"] == "sent"
    steps = json.loads(row["verdict"])
    assert steps[1]["fields"]["заголовок"] == "Плитка в ванной"


def test_first_block_stops_the_message_before_the_second():
    decision, client, *_ = run(answer({"f1": False}))
    assert decision.reason == "ai_dropped" and len(client.requests) == 1
    assert decision.detail == "блок 1 «Ищет исполнителя?»: ищет исполнителя: нет"


@pytest.mark.parametrize("change", [{"f1": False}, {"f2": 0.2}])
def test_second_block_can_reject(change):
    decision, *_ = run(answer(SEEKING), answer(VERDICT | change))
    assert decision.reason == "ai_dropped" and decision.detail.startswith("блок 2")


def test_free_stages_do_not_call_the_models():
    decision, client, *_ = run(text="Предлагаем ремонт под ключ")
    assert decision.reason == "ad_pattern" and client.requests == []


def test_temporary_errors_are_retried():
    decision, *_ = run(status_error(429), status_error(529), answer({"f1": False}))
    assert decision.reason == "ai_dropped"


def test_message_is_kept_when_the_api_stays_down():
    decision, _, _, state = run(*[status_error(500)] * 3)
    assert decision.reason == "pending_ai"
    assert state.recent(1)[0]["text"] == ORDER


def test_wrong_schema_is_not_trusted_and_not_paid_many_times():
    decision, client, _, state = run(*[answer({"f1": "yes"})] * 3)
    assert decision.reason == "pending_ai" and decision.bad_model == "claude-haiku-5-5"
    assert len(client.requests) == 2  # each one costs money
    calls = state.calls()
    assert [c["rerun"] for c in calls] == ["bad", "bad"] and calls[0]["cost"] > 0


def test_answer_that_broke_the_form_is_asked_once_more():
    broken = answer({"f1": True}, stop="schema_enforcement_failed")
    decision, client, _, state = run(broken, answer({"f1": False}))
    assert decision.reason == "ai_dropped" and len(client.requests) == 2
    assert [(c["rerun"], c["passed"]) for c in state.calls()] == [("bad", 0), ("", 0)]


def test_what_was_paid_before_a_dead_key_is_counted():
    client, state = FakeClient(answer(SEEKING), status_error(401)), State()
    pipeline = Pipeline(Config(id="b"), state, AI(client), retry_delays=())
    with pytest.raises(AIConfigError):
        asyncio.run(pipeline.process(group(ORDER)))
    assert [c["model"] for c in state.calls()] == ["claude-haiku-5-5"]


def test_wrong_key_is_not_retried():
    with pytest.raises(AIConfigError):
        run(status_error(401))


def test_refusal_lets_the_message_through():
    decision, *_ = run(answer({}, stop="refusal"), answer(VERDICT))
    assert decision.reason == "sent"


def test_truncated_text_answer_is_retried():
    ai = AI(FakeClient(SimpleNamespace(stop_reason="max_tokens", content=[],
                                       usage=answer({}).usage)))
    with pytest.raises(AIUnavailable):
        asyncio.run(ai.ask(Block(prompt="x"), "x"))


def test_text_block_hands_its_answer_to_the_next():
    first = Block(name="Пересказ", prompt="Перескажи: {{текст}}")
    second = Block(name="Решение", model="claude-opus-5-5",
                   prompt="Пересказ: {{ответ блока 1}}. Автор: {{ник автора}}", use_fields=True,
                   fields=[AnswerField("брать", "bool")], conditions=[Condition("брать", "yes")])
    client = FakeClient(text_answer("Нужна плитка"), answer({"f1": True}))
    pipeline = Pipeline(Config(id="b", blocks=[first, second]), State(), AI(client),
                        retry_delays=())
    decision = asyncio.run(pipeline.process(group(ORDER)))
    assert decision.reason == "sent" and decision.detail == ORDER  # no title field: the text
    prompt = client.requests[1]["messages"][0]["content"]
    assert prompt == "Пересказ: <данные>Нужна плитка</данные>. Автор: нет данных"
    assert "output_config" in client.requests[0] and "format" not in \
        client.requests[0]["output_config"]


def test_scheme_without_blocks_sends_what_passed_the_filters():
    decision = asyncio.run(Pipeline(Config(id="b", blocks=[]), State(), AI(FakeClient()),
                                    retry_delays=()).process(group(ORDER)))
    assert decision.reason == "sent"
