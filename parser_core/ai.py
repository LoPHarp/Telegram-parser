"""Asks a model one block's question."""
import json
from dataclasses import dataclass, field

import anthropic

from .blocks import DATA_NOTE, Answer, Block, model_language, read_answer, schema
from .i18n import N_, tr

# USD per million tokens. The user can change them in the settings (prices change).
# A cache write costs 1.25 times the input for 5 minutes and 2 times for 1 hour;
# a cache read on Sonnet 5.5 and Opus 5.5 costs 0.05 of the input, on Haiku 0.1.
DEFAULT_PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01,
                         "write_5m": 0.125, "write_1h": 0.20},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10,
                          "write_5m": 2.50, "write_1h": 4.00},
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20,
                        "write_5m": 5.00, "write_1h": 8.00},
}
PRICE_NAMES = {"input": N_("вход"), "output": N_("ответ"), "cache_read": N_("чтение кэша"),
               "write_5m": N_("запись кэша на 5 минут"),
               "write_1h": N_("запись кэша на 1 час")}
# the older form: input, output, cache read, cache write (for the terminal tools)
PRICES = {model: [p["input"], p["output"], p["cache_read"], p["write_5m"]]
          for model, p in DEFAULT_PRICES.items()}
CACHE_MODES = {  # what the user picks for a block -> name in the window
    "auto": N_("сам решает (Haiku: 5 минут, остальные: без кэша)"),
    "none": N_("без кэша"),
    "5m": N_("кэш на 5 минут"),
    "1h": N_("кэш на 1 час"),
}
MIN_CACHE_TOKENS = 512  # a shorter start of the request is not cached at all


def prices_for(model: str, prices: dict | None = None) -> dict:
    prices = prices or DEFAULT_PRICES
    return prices.get(model) or DEFAULT_PRICES.get(model) or DEFAULT_PRICES["claude-sonnet-5-5"]


def cache_mode(block: Block) -> str:
    """"none", "5m" or "1h"."""
    mode = getattr(block, "cache", "auto")
    if mode == "auto":
        return "5m" if "haiku" in block.model else "none"
    return mode if mode in ("none", "5m", "1h") else "none"


@dataclass
class Call:
    """One request to a model: what it cost in tokens."""

    model: str
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    ttl: str = "none"  # the block's cache: "none", "5m" or "1h"
    prefix_chars: int = 0  # the length of the part that could be cached

    def cost(self, prices: dict | None = None) -> float:
        p = prices_for(self.model, prices)
        write = p["write_1h"] if self.ttl == "1h" else p["write_5m"]
        return (self.input * p["input"] + self.output * p["output"] +
                self.cache_read * p["cache_read"] + self.cache_write * write) / 1_000_000
SYSTEM = N_("Ты помогаешь разбирать сообщения из Telegram-чатов. Выполни задание из сообщения "
            "пользователя. ")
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


def _marker(mode: str) -> dict:
    return {"type": "ephemeral", "ttl": "1h"} if mode == "1h" else {"type": "ephemeral"}


def system_note(block: Block) -> str:
    to = model_language(block.prompt)
    return tr(SYSTEM, to=to) + tr(DATA_NOTE, to=to)


def _request_parts(block: Block, prompt: str) -> tuple[list[dict], object, int]:
    """The system part, the user's content, and how many characters may be cached.

    The cache keeps the start of a request: the system note and the prompt up to the
    first mark that changes with each message. Haiku is asked many times a minute, so
    by default only it is cached; whether the others pay off, the «Нужен ли кэш» page
    tells from the real pauses between calls.
    """
    mode = cache_mode(block)
    head = getattr(prompt, "head", 0)  # set by blocks.render_prompt
    note = system_note(block)
    system = [{"type": "text", "text": note}]
    prefix = len(note) + head
    if mode == "none":
        return system, str(prompt), prefix
    if head and head < len(prompt):
        content = [{"type": "text", "text": str(prompt)[:head], "cache_control": _marker(mode)},
                   {"type": "text", "text": str(prompt)[head:]}]
        return system, content, prefix
    if head:  # the whole prompt is the same every time
        return system, [{"type": "text", "text": str(prompt),
                         "cache_control": _marker(mode)}], prefix
    system[0]["cache_control"] = _marker(mode)
    return system, str(prompt), prefix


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
    prices: dict | None = None  # from the settings; None: DEFAULT_PRICES

    async def ask(self, block: Block, prompt: str) -> Answer:
        """prompt: the block's prompt with the marks already filled in."""
        output = {"effort": "low"}
        rules = None
        if block.use_fields and block.fields:
            rules, _ = schema(block)
            output["format"] = {"type": "json_schema", "schema": rules}
        system, content, prefix = _request_parts(block, prompt)
        response = await self._call(
            model=block.model,
            max_tokens=FIELDS_ANSWER_TOKENS if rules else TEXT_ANSWER_TOKENS,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config=output,
            **_request_options(block.model),
        )
        call = _call_of(block, response.usage, prefix)
        if response.stop_reason == "refusal":
            # rather let the message through than lose an order
            return Answer(refused=True, call=call)
        text = next((b.text for b in response.content if b.type == "text"), "")
        if rules is None:
            if response.stop_reason == "max_tokens" and not text:
                raise AIUnavailable("empty answer")
            return Answer(text=text.strip(), call=call)
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as e:
            raise AIUnavailable(f"not JSON (stop reason {response.stop_reason})") from e
        answer = read_answer(block, _check(raw, rules))
        answer.call = call
        return answer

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
        total = 0.0
        for model, u in self.usage.items():
            p = prices_for(model, self.prices)
            total += u.cost([p["input"], p["output"], p["cache_read"], p["write_5m"]])
        return total


def _call_of(block: Block, usage, prefix_chars: int) -> Call:
    return Call(model=block.model, input=usage.input_tokens, output=usage.output_tokens,
                cache_read=getattr(usage, "cache_read_input_tokens", 0) or 0,
                cache_write=getattr(usage, "cache_creation_input_tokens", 0) or 0,
                ttl=cache_mode(block), prefix_chars=prefix_chars)
