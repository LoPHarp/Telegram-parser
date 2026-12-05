"""Asks a model one block's question."""
import json
from dataclasses import dataclass, field

import anthropic

from .blocks import DATA_NOTE, Answer, Block, read_answer, schema

# USD per million tokens: input, output, cache read, cache write (for the terminal tools)
PRICES = {
    "claude-haiku-5-5": [0.10, 0.50, 0.01, 0.125],
    "claude-sonnet-5-5": [2.00, 10.00, 0.10, 2.50],
    "claude-opus-5-5": [4.00, 20.00, 0.20, 5.00],
}
SYSTEM = ("Ты помогаешь разбирать сообщения из Telegram-чатов. Выполни задание из сообщения "
          "пользователя. " + DATA_NOTE)
TEXT_ANSWER_TOKENS = 1500
FIELDS_ANSWER_TOKENS = 4000


class AIUnavailable(Exception):
    """Temporary: keep the message and try again later."""


class AIConfigError(Exception):
    """Wrong key, wrong model name and the like: retrying will not help."""

    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


@dataclass
class Usage:
    calls: int = 0
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0

    def add(self, usage) -> None:
        self.calls += 1
        self.input += usage.input_tokens
        self.output += usage.output_tokens
        self.cache_read += getattr(usage, "cache_read_input_tokens", 0) or 0
        self.cache_write += getattr(usage, "cache_creation_input_tokens", 0) or 0

    def cost(self, prices: list[float]) -> float:
        counts = (self.input, self.output, self.cache_read, self.cache_write)
        return sum(n * p for n, p in zip(counts, prices)) / 1_000_000


def _check(data: dict, rules: dict) -> dict:
    types = {"boolean": bool, "string": str, "number": (int, float)}
    if not isinstance(data, dict) or set(data) != set(rules["properties"]):
        raise AIUnavailable("model answer does not match the schema")
    for name, rule in rules["properties"].items():
        value = data[name]
        ok = isinstance(value, types[rule["type"]]) and value in rule.get("enum", [value])
        if rule["type"] == "number" and isinstance(value, bool):
            ok = False
        if not ok:
            raise AIUnavailable(f"model answer has a wrong value in {name!r}")
    return data


def _request_options(model: str) -> dict:
    """Thinking and fallbacks differ by model; effort is low everywhere: the tasks are short."""
    if "haiku" in model:
        return {"thinking": {"type": "disabled"}}  # allowed on Haiku 5.5 at low effort
    # Sonnet 5.5 and Opus 5.5 always think a little; if a safety classifier declines,
    # the API retries on another model by itself.
    return {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


@dataclass
class AI:
    client: anthropic.AsyncAnthropic
    usage: dict[str, Usage] = field(default_factory=dict)  # by model

    async def ask(self, block: Block, prompt: str) -> Answer:
        """prompt: the block's prompt with the marks already filled in."""
        output = {"effort": "low"}
        rules = None
        if block.use_fields and block.fields:
            rules, _ = schema(block)
            output["format"] = {"type": "json_schema", "schema": rules}
        response = await self._call(
            model=block.model,
            max_tokens=FIELDS_ANSWER_TOKENS if rules else TEXT_ANSWER_TOKENS,
            system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": prompt}],
            output_config=output,
            **_request_options(block.model),
        )
        if response.stop_reason == "refusal":
            return Answer(refused=True)  # rather let the message through than lose an order
        text = next((b.text for b in response.content if b.type == "text"), "")
        if rules is None:
            if response.stop_reason == "max_tokens" and not text:
                raise AIUnavailable("empty answer")
            return Answer(text=text.strip())
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as e:
            raise AIUnavailable(f"not JSON (stop reason {response.stop_reason})") from e
        return read_answer(block, _check(raw, rules))

    async def _call(self, **request):
        try:
            response = await self.client.beta.messages.create(**request)
        except anthropic.APIConnectionError as e:
            raise AIUnavailable("no connection") from e
        except anthropic.APIStatusError as e:
            if e.status_code in (408, 409, 429) or e.status_code >= 500:
                raise AIUnavailable(f"API error {e.status_code}") from e
            raise AIConfigError(f"API error {e.status_code}: {e.message}", e.status_code) from e
        self.usage.setdefault(request["model"], Usage()).add(response.usage)
        return response

    def cost(self) -> float:
        return sum(u.cost(PRICES.get(model, PRICES["claude-sonnet-5-5"]))
                   for model, u in self.usage.items())
