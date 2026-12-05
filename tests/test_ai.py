import asyncio
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from helpers import group
from parser_core.ai import AI, AIConfigError, AIUnavailable
from parser_core.config import BotConfig as Config
from parser_core.pipeline import Pipeline
from parser_core.state import State

ORDER = "Нужен мастер положить плитку в ванной"
VERDICT = {"match": True, "confidence": 0.9, "title": "Плитка в ванной", "summary": "s",
           "work_type": "плитка", "size": "small", "district": None, "budget": None,
           "urgency": None}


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
    ai = AI(Config(), client)
    pipeline = Pipeline(Config(), state, ai, retry_delays=(0, 0))
    decision = asyncio.run(pipeline.process(group(text)))
    return decision, client, ai, state


def test_order_goes_through_both_models():
    decision, client, ai, state = run(answer({"seeking": True}), answer(VERDICT))
    assert decision.reason == "sent" and decision.verdict.title == "Плитка в ванной"
    assert [r["model"] for r in client.requests] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert Config().crew_description in client.requests[1]["system"][0]["text"]
    assert ai.cost() > 0
    assert state.recent(1)[0]["reason"] == "sent"


def test_haiku_stops_the_message_before_sonnet():
    decision, client, *_ = run(answer({"seeking": False}))
    assert decision.reason == "ai_not_seeking" and len(client.requests) == 1


@pytest.mark.parametrize("change", [{"match": False}, {"confidence": 0.2}])
def test_sonnet_can_reject(change):
    decision, *_ = run(answer({"seeking": True}), answer(VERDICT | change))
    assert decision.reason == "ai_not_match"


def test_free_stages_do_not_call_the_models():
    decision, client, *_ = run(text="Предлагаем ремонт под ключ")
    assert decision.reason == "ad_pattern" and client.requests == []


def test_temporary_errors_are_retried():
    decision, *_ = run(status_error(429), status_error(529), answer({"seeking": False}))
    assert decision.reason == "ai_not_seeking"


def test_message_is_kept_when_the_api_stays_down():
    decision, _, _, state = run(*[status_error(500)] * 3)
    assert decision.reason == "pending_ai"
    assert state.recent(1)[0]["text"] == ORDER


def test_wrong_schema_is_not_trusted():
    decision, *_ = run(*[answer({"seeking": "yes"})] * 3)
    assert decision.reason == "pending_ai"


def test_wrong_key_is_not_retried():
    with pytest.raises(AIConfigError):
        run(status_error(401))


def test_haiku_refusal_goes_on_to_sonnet():
    decision, *_ = run(answer({}, stop="refusal"), answer(VERDICT))
    assert decision.reason == "sent"


def test_truncated_answer_is_retried():
    ai = AI(Config(), FakeClient(SimpleNamespace(
        stop_reason="max_tokens", content=[], usage=answer({}).usage)))
    with pytest.raises(AIUnavailable):
        asyncio.run(ai.seeking(ORDER))


def test_empty_description_still_gives_the_model_a_rule():
    from parser_core.ai import NO_CREW
    client = FakeClient(answer(VERDICT), answer(VERDICT))
    asyncio.run(AI(Config(), client).assess(ORDER))
    asyncio.run(AI(Config(crew_description="Берём только плитку"), client).assess(ORDER))
    empty, filled = (r["system"][0]["text"] for r in client.requests)
    assert NO_CREW in empty
    assert "Берём только плитку" in filled and NO_CREW not in filled
