"""Requests to the other companies, on made-up servers: nothing here costs money."""
import asyncio
import json
import time
from datetime import datetime, timezone

import httpx
import pytest

from parser_core.ai import AI, AIBadAnswer, AIConfigError, AIUnavailable, Call
from parser_core.blocks import AnswerField, Block, estimate_cost
from parser_core.catalog import Catalog
from parser_core.clients import Chat, Found, Gemini, company_client
from parser_core.engine import make_ai
from parser_core.i18n import tr
from parser_core.providers import (
    COMPANIES,
    DEFAULT_PRICES,
    company_of,
    known,
    light,
    model_name,
    rate_now,
    suits,
)

CHAT = {"openai": "openai:gpt-6.1-terra", "deepseek": "deepseek:deepseek-v4-pro",
        "xai": "xai:grok-4.7", "openrouter": "openrouter:mistralai/mistral-5-flash"}
KEY = "secret-key-123"


def chat(content, usage=None, **choice):
    return {"choices": [{"message": {"content": content}, "finish_reason": "stop"} | choice],
            "usage": usage or {"prompt_tokens": 1000, "completion_tokens": 100,
                               "total_tokens": 1100}}


def gemini(content, usage=None, end="STOP"):
    return {"candidates": [{"content": {"parts": [{"text": "hm", "thought": True},
                                                  {"text": content}]}, "finishReason": end}],
            "usageMetadata": usage or {"promptTokenCount": 1000, "candidatesTokenCount": 100}}


class Server:
    """Gives the scripted answers one by one: a dict is a good one, a pair is an error."""

    def __init__(self, *script):
        self.script, self.requests = list(script), []

    def __call__(self, request):
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        status, body = item if isinstance(item, tuple) else (200, item)
        return httpx.Response(status, json=body)

    @property
    def bodies(self):
        return [json.loads(r.content) for r in self.requests]

    def client(self, company):
        http = httpx.AsyncClient(transport=httpx.MockTransport(self))
        return company_client(COMPANIES[company], KEY, http)


def block(model, by_fields=True):
    return Block(model=model, prompt="Это заказ? {{текст}}", use_fields=by_fields,
                 fields=[AnswerField("заказ", "bool")])


def ask(server, model, by_fields=True):
    company = company_of(model).id
    ai = AI(others={company: server.client(company)})
    return asyncio.run(ai.ask(block(model, by_fields), "Это заказ? Нужна реновация"))


@pytest.mark.parametrize("company", CHAT)
def test_chat_companies_answer_by_fields(company):
    server = Server(chat('{"f1": true}'))
    answer = ask(server, CHAT[company])
    assert answer.data == {"заказ": True}
    [request], [body] = server.requests, server.bodies
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert str(request.url) == COMPANIES[company].url + "/chat/completions"
    assert body["model"] == CHAT[company].split(":", 1)[1]
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    if company == "deepseek":  # it has no schema: the form is told in words
        assert body["response_format"] == {"type": "json_object"}
        assert '"f1"' in body["messages"][0]["content"]
    else:
        rules = body["response_format"]["json_schema"]
        assert rules["strict"] and rules["schema"]["additionalProperties"] is False
        assert '"f1"' not in body["messages"][0]["content"]
    if company == "openrouter":
        assert body["provider"]["data_collection"] == "deny"
        assert body["reasoning"] == {"effort": "low"}
    else:
        assert body["reasoning_effort"] == "low"
    assert (answer.call.input, answer.call.output) == (1000, 100)


def test_gemini_answers_by_fields():
    usage = {"promptTokenCount": 1000, "cachedContentTokenCount": 400,
             "candidatesTokenCount": 50, "thoughtsTokenCount": 70}
    server = Server(gemini('{"f1": false}', usage))
    answer = ask(server, "google:gemini-3.8-flash")
    [request], [body] = server.requests, server.bodies
    assert answer.data == {"заказ": False}
    assert request.url.path == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert request.headers["x-goog-api-key"] == KEY and KEY not in str(request.url)
    options = body["generationConfig"]
    assert options["responseFormat"]["text"]["schema"]["required"] == ["f1"]
    assert options["thinkingConfig"] == {"thinkingLevel": "low"}
    assert "Telegram" in body["system_instruction"]["parts"][0]["text"]
    call = answer.call  # the thinking is paid as a part of the answer
    assert (call.input, call.cache_read, call.output) == (600, 400, 120)


def test_plain_text_answer():
    answer = ask(Server(gemini(" Нужна реновация ")), "google:gemini-3.8-flash", by_fields=False)
    assert answer.text == "Нужна реновация" and answer.data is None
    server = Server(chat("Да"))
    assert ask(server, CHAT["openai"], by_fields=False).text == "Да"
    assert "response_format" not in server.bodies[0]


def test_small_models_do_not_think():
    server = Server(chat('{"f1": true}'))
    ask(server, "openai:gpt-6-luna")
    assert server.bodies[0]["reasoning_effort"] == "none"
    server = Server(gemini('{"f1": true}'))
    ask(server, "google:gemini-3.5-flash-lite")
    assert server.bodies[0]["generationConfig"]["thinkingConfig"]["thinkingLevel"] == "minimal"
    server = Server(chat('{"f1": true}'))
    ask(server, "deepseek:deepseek-flash")
    assert server.bodies[0]["thinking"] == {"type": "disabled"}


def refusal(status, message, code=""):
    return status, {"error": {"message": message, "code": code}}


def test_what_a_model_does_not_know_is_left_out_and_remembered():
    server = Server(refusal(400, "Unsupported value: 'reasoning_effort' does not support 'none'"),
                    refusal(400, "Invalid parameter: response_format json_schema"),
                    refusal(400, "Unsupported parameter: max_completion_tokens"),
                    chat('Вот ответ:\n```json\n{"f1": true}\n```'), chat('{"f1": true}'))
    client = server.client("openai")
    ai = AI(others={"openai": client})
    mine = block("openai:gpt-6-luna")
    assert asyncio.run(ai.ask(mine, "?")).data == {"заказ": True}
    last = server.bodies[-1]
    assert last["reasoning_effort"] == "low" and "max_tokens" in last
    assert last["response_format"] == {"type": "json_object"}
    assert '"f1"' in last["messages"][0]["content"]
    asyncio.run(ai.ask(mine, "?"))
    assert len(server.requests) == 5 and server.bodies[-1] == last  # no more refusals


def test_gemini_form_of_the_past():
    server = Server(refusal(400, 'Unknown name "responseFormat" at generation_config'),
                    gemini('{"f1": true}'))
    assert ask(server, "google:gemini-3.8-flash").data == {"заказ": True}
    assert "responseJsonSchema" in server.bodies[1]["generationConfig"]


def test_router_without_a_fitting_place():
    server = Server(*[refusal(404, "No endpoints found that can handle the parameters")] * 9)
    with pytest.raises(AIConfigError) as caught:
        ask(server, CHAT["openrouter"])
    assert caught.value.code == 404 and len(server.requests) == 4  # it does not go round forever


@pytest.mark.parametrize("model, error, code", [
    (CHAT["openai"], refusal(401, f"Incorrect API key provided: {KEY}"), 401),
    (CHAT["openai"], refusal(429, "You exceeded your current quota", "insufficient_quota"), 402),
    (CHAT["openai"], refusal(403, "Not supported", "unsupported_country_region_territory"), 451),
    (CHAT["openai"], refusal(404, "The model does not exist"), 404),
    (CHAT["deepseek"], refusal(402, "Insufficient Balance"), 402),
    (CHAT["xai"], (403, {"code": "forbidden", "error": "Your team has used all credits"}), 402),
    ("google:gemini-3.8-flash", refusal(400, "API key not valid. Please pass a valid key"), 401),
    ("google:gemini-3.8-flash", refusal(400, "User location is not supported"), 451),
])
def test_errors_that_need_the_user(model, error, code):
    with pytest.raises(AIConfigError) as caught:
        ask(Server(error), model)
    assert caught.value.code == code and caught.value.company == company_of(model).id
    assert KEY not in str(caught.value)


@pytest.mark.parametrize("error", [
    refusal(429, "Rate limit reached"), refusal(500, "oops"), refusal(503, "overloaded"),
    httpx.ConnectError("no route"), httpx.ReadTimeout("slow"), (200, {"unexpected": 1}),
    (200, {"error": {"message": "Upstream failed", "code": 502}}),
])
def test_errors_that_pass(error):
    with pytest.raises(AIUnavailable) as caught:
        ask(Server(error), CHAT["openrouter"])
    assert not isinstance(caught.value, AIBadAnswer)


def test_google_free_limit_is_only_a_pause():
    error = refusal(429, "You exceeded your current quota, please check your plan and billing")
    with pytest.raises(AIUnavailable):
        ask(Server(error), "google:gemini-3.8-flash")


@pytest.mark.parametrize("text", ["", "да, это заказ", '{"f1": "yes"}', '{"f2": true}',
                                  '{"f1": tr'])
def test_answer_in_a_wrong_form_is_still_paid(text):
    with pytest.raises(AIBadAnswer) as caught:
        ask(Server(chat(text)), CHAT["openai"])
    assert caught.value.model == CHAT["openai"]
    assert caught.value.call.cost() == pytest.approx((1000 * 1 + 100 * 5) / 1e6)


def test_refusals_let_the_message_through():
    assert ask(Server(chat("", finish_reason="content_filter")), CHAT["openai"]).refused
    assert ask(Server(chat(None, message={"refusal": "I can't"})), CHAT["openai"]).refused
    blocked = {"promptFeedback": {"blockReason": "SAFETY"},
               "usageMetadata": {"promptTokenCount": 10}}
    assert ask(Server(blocked), "google:gemini-3.8-flash").refused
    assert ask(Server(gemini("", end="SAFETY")), "google:gemini-3.8-flash").refused


def test_no_key_for_the_company():
    with pytest.raises(AIConfigError) as caught:
        asyncio.run(AI().ask(block(CHAT["xai"]), "?"))
    assert caught.value.company == "xai" and caught.value.code == 401
    with pytest.raises(AIConfigError):
        asyncio.run(AI().ask(block("claude-haiku-5-5"), "?"))


# --- money ---

def test_costs_of_different_companies():
    hidden = {"prompt_tokens": 1000, "completion_tokens": 10, "total_tokens": 1110,
              "prompt_tokens_details": {"cached_tokens": 400}}
    call = ask(Server(chat('{"f1": true}', hidden)), CHAT["xai"]).call
    assert (call.input, call.cache_read, call.output) == (600, 400, 110)  # with the thinking
    said = {"prompt_tokens": 1000, "completion_tokens": 10, "total_tokens": 1010, "cost": 0.0123}
    call = ask(Server(chat('{"f1": true}', said)), CHAT["openrouter"]).call
    assert call.cost() == 0.0123  # OpenRouter tells what it took
    assert Call("openai:gpt-9-new", 1000, 10).cost() is None
    assert Call("openai:gpt-9-new", 1000, 10).cost(
        {"openai:gpt-9-new": {"input": 1, "output": 1}}) == pytest.approx(0.00101)


def test_deepseek_takes_more_at_busy_hours():
    def at(day, hour):
        return datetime(2026, 12, day, hour, 30, tzinfo=timezone.utc).timestamp()

    assert rate_now("deepseek:deepseek-flash", at(23, 7)) == 2.0  # Wednesday
    assert rate_now("deepseek:deepseek-flash", at(23, 5)) == 1.0
    assert rate_now("deepseek:deepseek-flash", at(26, 7)) == 1.0  # Saturday
    assert rate_now("openai:gpt-6-luna", at(23, 7)) == 1.0


def test_estimate_needs_every_price():
    chain = [block("claude-haiku-5-5"), block("openai:gpt-9-new")]
    assert estimate_cost(chain[:1], 1000, 200) > 0
    assert estimate_cost(chain, 1000, 200) is None


# --- names and lists ---

@pytest.mark.parametrize("model, name", [
    ("claude-haiku-5-5", "Haiku 5.5"), ("claude-sonnet-6", "Sonnet 6"),
    ("openai:gpt-6.1-terra", "GPT-6.1 Terra"), ("xai:grok-4.7", "Grok 4.7"),
    ("google:gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite"),
    ("deepseek:deepseek-v4-pro", "DeepSeek V4 Pro"),
    ("openrouter:anthropic/claude-sonnet-5.6", "Claude Sonnet 5.6 (OpenRouter)")])
def test_model_names(model, name):
    assert model_name(model) == name


def test_only_models_for_reading_texts_are_offered():
    good = {"openai": ["gpt-6-luna", "gpt-6.3-astra", "gpt-7"],
            "google": ["gemini-3.5-flash-lite", "gemini-4-carbon", "gemini-3.1-pro"],
            "anthropic": ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-6"],
            "xai": ["grok-4.3", "grok-5"], "deepseek": ["deepseek-flash"],
            "openrouter": ["mistralai/mistral-5-flash"]}
    bad = {"openai": ["gpt-6-luna-2026-05-01", "gpt-6-audio", "gpt-4o", "gpt-6-realtime",
                      "text-embedding-3", "gpt-6.1-codex", "o3"],
           "google": ["gemini-2.0-flash", "gemini-3.5-flash-image", "gemini-3.8-flash-preview",
                      "gemma-4", "gemini-embedding-2", "gemini-3.5-flash-tts"],
           "anthropic": ["claude-haiku-4-5", "claude-sonnet-5", "claude-opus-5-5-20260901"],
           "xai": ["grok-3", "grok-4", "grok-imagine-image"],
           "openrouter": ["openai/gpt-6-luna:batch", "auto"]}
    assert not [m for c, names in good.items() for m in names if not suits(c, m)]
    assert not [m for c, names in bad.items() for m in names if suits(c, m)]


def test_every_built_in_model_can_be_asked():
    for c in COMPANIES.values():
        assert c.cheap in DEFAULT_PRICES and c.smart in DEFAULT_PRICES and light(c.cheap) == (
            c.id != "xai")
    assert all(known(m) and suits(company_of(m).id, m.split(":", 1)[-1]) for m in DEFAULT_PRICES)
    assert not known("gpt-6-luna") and not known("nobody:x") and not known("openai:")


def test_lists_of_the_companies():
    def listed(company, data):
        return {f.name: f.prices for f in asyncio.run(Server(*data).client(company).models())}

    assert listed("openai", [{"data": [{"id": "gpt-6-luna"}, {"id": "whisper-2"}]}]) == {
        "gpt-6-luna": None}
    assert list(listed("google", [{"models": [
        {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-4-carbon", "supportedGenerationMethods": ["embedContent"]}]}]
    )) == ["gemini-3.8-flash"]
    assert listed("xai", [{"models": [{
        "id": "grok-4.7", "prompt_text_token_price": 20000, "completion_text_token_price": 60000,
        "cached_prompt_text_token_price": 5000}]}]) == {
            "grok-4.7": {"input": 2.0, "output": 6.0, "cache_read": 0.5}}

    def routed(name, price="0.000002", **extra):
        return {"id": name, "pricing": {"prompt": price, "completion": "0.00001"},
                "supported_parameters": ["structured_outputs"]} | extra

    found = listed("openrouter", [{"data": {"label": "me"}}, {"data": [
        routed("mistralai/a"), routed("x/varies", "-1"), routed("x/deaf", supported_parameters=[]),
        routed("x/draws", architecture={"output_modalities": ["image", "text"]})]}])
    assert found == {"mistralai/a": {"input": 2.0, "output": 10.0, "cache_read": 2.0}}


def test_catalog_is_kept_and_survives_damage(tmp_path):
    path = tmp_path / "models.json"
    catalog = Catalog(path)
    assert "claude-sonnet-5-6" in catalog.models("anthropic") and catalog.stale("openai")
    catalog.put("openai", [Found("gpt-8-sun")])
    catalog.put("anthropic", [Found("claude-sonnet-6-1")])
    catalog.put("google", [])  # an empty list is a mistake of theirs
    catalog.put("openrouter", [Found("openai/gpt-8-sun", {"input": 1, "output": 2}),
                               Found("anthropic/claude-sonnet-6.1", {"input": 3, "output": 4})])
    again = Catalog(path)
    assert again.models("openai") == ["openai:gpt-8-sun"] and not again.stale("openai")
    assert again.stale("openai", time.time() + 2 * 86400)
    assert "google:gemini-3.8-flash" in again.models("google")
    prices = again.prices()
    assert prices["openai:gpt-8-sun"] == {"input": 1, "output": 2}
    assert prices["claude-sonnet-6-1"] == {"input": 3, "output": 4}
    path.write_text("{broken")
    assert Catalog(path).models("openai") == [m for m in DEFAULT_PRICES
                                              if m.startswith("openai:")]


def test_schema_in_words_follows_the_prompt():
    server = Server(chat('{"f1": true}'))
    english = Block(model=CHAT["deepseek"], prompt="Is it a lead? {{текст}}", use_fields=True,
                    fields=[AnswerField("lead", "bool")])
    asyncio.run(AI(others={"deepseek": server.client("deepseek")}).ask(english, "Is it a lead?"))
    system = server.bodies[0]["messages"][0]["content"]
    assert "JSON" in system and "Ответь" not in system
    assert tr("Ответь только одним объектом JSON, без пояснений, строго по этой схеме: {}", "",
              to="en").strip() in system


def test_every_key_gets_its_own_company():
    ai = make_ai({"anthropic": "a", "google": "g", "openai": "o"})
    assert {name: type(client) for name, client in ai.others.items()} == {
        "google": Gemini, "openai": Chat}
    assert ai.client is not None and make_ai({"openai": "o"}).client is None
    asyncio.run(ai.close())
