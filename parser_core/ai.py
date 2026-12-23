"""Asks a model one block's question."""
import json
import time
from dataclasses import dataclass, field

import anthropic

from .blocks import DATA_NOTE, Answer, Block, model_language, read_answer, schema
from .clients import NO_KEY, AIBadAnswer, AIConfigError, AIUnavailable, Client, Reply
from .i18n import N_, tr
from .providers import DEFAULT_PRICES, light, rate_now, split

PRICE_NAMES = {"input": N_("вход"), "output": N_("ответ"), "cache_read": N_("чтение кэша"),
               "write_5m": N_("запись кэша на 5 минут"),
               "write_1h": N_("запись кэша на 1 час")}
CACHE_MODES = {  # what the user picks for a block -> name in the window
    "auto": N_("сам решает: только Haiku, 5 минут"),
    "none": N_("без кэша"),
    "5m": N_("кэш на 5 минут"),
    "1h": N_("кэш на 1 час"),
}
MIN_CACHE_TOKENS = 512  # a shorter start of the request is not cached at all


def prices_for(model: str, prices: dict | None = None) -> dict | None:
    """USD per million tokens; None: nobody knows this model's prices yet.

    prices: the table from the settings, it may tell only a part of a model's prices.
    """
    own = (prices or {}).get(model) or {}
    found = DEFAULT_PRICES.get(model, {}) | own
    if not {"input", "output"} <= set(found):
        return None
    rest = dict.fromkeys(("cache_read", "write_5m", "write_1h"), found["input"])
    return rest | found


def is_claude(model: str) -> bool:
    return split(model)[0] == "anthropic"


def cache_mode(block: Block) -> str:
    """"none", "5m" or "1h". Only Claude's cache is told what to keep; others do it alone."""
    if not is_claude(block.model):
        return "none"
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
    rate: float = 1.0  # some companies take more at busy hours
    exact: float | None = None  # dollars, if the company said it itself

    def cost(self, prices: dict | None = None) -> float | None:
        """Dollars; None if the model's prices are not known."""
        if self.exact is not None:
            return self.exact
        p = prices_for(self.model, prices)
        if p is None:
            return None
        write = p["write_1h"] if self.ttl == "1h" else p["write_5m"]
        return self.rate * (self.input * p["input"] + self.output * p["output"] +
                            self.cache_read * p["cache_read"]
                            + self.cache_write * write) / 1_000_000


SYSTEM = N_("Ты помогаешь разбирать сообщения из Telegram-чатов. Выполни задание из сообщения "
            "пользователя. ")
TEXT_ANSWER_TOKENS = 1500
FIELDS_ANSWER_TOKENS = 4000
THINKING_TOKENS = 4000


def _check(data: dict, rules: dict) -> dict:
    types = {"boolean": bool, "string": str, "number": (int, float)}
    if not isinstance(data, dict) or set(data) != set(rules["properties"]):
        raise ValueError("model answer does not match the schema")
    for name, rule in rules["properties"].items():
        value = data[name]
        ok = isinstance(value, types[rule["type"]]) and value in rule.get("enum", [value])
        if rule["type"] == "number" and isinstance(value, bool):
            ok = False
        if not ok:
            raise ValueError(f"model answer has a wrong value in {name!r}")
    return data


def _json_in(text: str) -> dict:
    """The object in the answer. Some models put it into a ``` frame or add a word or two."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("not JSON")
    return json.loads(text[start:end + 1])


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
    if light(model):
        return {"thinking": {"type": "disabled"}}  # allowed on Haiku 5.5 at low effort
    # Sonnet and Opus always think a little; if a safety classifier declines,
    # the API retries on another model by itself.
    return {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


@dataclass
class AI:
    """Asks each block's model at its own company."""

    client: anthropic.AsyncAnthropic | None = None
    prices: dict | None = None  # from the settings and the lists; None: what is built in
    others: dict[str, Client] = field(default_factory=dict)  # by the company's id
    spent: float = 0.0  # dollars since the start

    async def ask(self, block: Block, prompt: str) -> Answer:
        """prompt: the block's prompt with the marks already filled in."""
        rules = schema(block)[0] if block.use_fields and block.fields else None
        limit = FIELDS_ANSWER_TOKENS if rules else TEXT_ANSWER_TOKENS
        started = time.time()
        if is_claude(block.model):
            reply, prefix = await self._claude(block, prompt, rules, limit)
        else:
            company, bare = split(block.model)
            if company not in self.others:
                raise AIConfigError("no key", NO_KEY, company, block.model)
            if not light(block.model):
                limit += THINKING_TOKENS  # these count the thinking as a part of the answer
            reply, prefix = await self.others[company].ask(
                bare, system_note(block), str(prompt), rules, limit, light(block.model)), 0
        call = Call(model=block.model, input=reply.input, output=reply.output,
                    cache_read=reply.cache_read, cache_write=reply.cache_write,
                    ttl=cache_mode(block), prefix_chars=prefix,
                    rate=rate_now(block.model, started), exact=reply.cost)
        self.spent += call.cost(self.prices) or 0
        if reply.refused:
            # rather let the message through than lose an order
            return Answer(refused=True, call=call)
        if rules is None:
            if not reply.text.strip():
                raise AIBadAnswer("empty answer", block.model, call)
            return Answer(text=reply.text.strip(), call=call)
        try:
            answer = read_answer(block, _check(_json_in(reply.text), rules))
        except ValueError as e:
            raise AIBadAnswer(str(e), block.model, call) from e
        answer.call = call
        return answer

    async def _claude(self, block: Block, prompt: str, rules: dict | None,
                      limit: int) -> tuple[Reply, int]:
        if self.client is None:
            raise AIConfigError("no key", NO_KEY, "anthropic", block.model)
        output = {"effort": "low"}
        if rules:
            output["format"] = {"type": "json_schema", "schema": rules}
        system, content, prefix = _request_parts(block, prompt)
        try:
            response = await self.client.beta.messages.create(
                model=block.model, max_tokens=limit, system=system,
                messages=[{"role": "user", "content": content}], output_config=output,
                **_request_options(block.model))
        except anthropic.APIConnectionError as e:
            raise AIUnavailable("no connection") from e
        except anthropic.APIStatusError as e:
            if e.status_code in (408, 409, 429) or e.status_code >= 500:
                raise AIUnavailable(f"API error {e.status_code}") from e
            raise AIConfigError(f"API error {e.status_code}: {e.message}", e.status_code,
                                "anthropic", block.model) from e
        usage, stop = response.usage, response.stop_reason
        # "schema_enforcement_failed": the text that came is not to be used
        text = "" if stop == "schema_enforcement_failed" else next(
            (b.text for b in response.content if b.type == "text"), "")
        return Reply(text=text, refused=stop == "refusal", cut=stop == "max_tokens",
                     input=usage.input_tokens, output=usage.output_tokens,
                     cache_read=getattr(usage, "cache_read_input_tokens", 0) or 0,
                     cache_write=getattr(usage, "cache_creation_input_tokens", 0) or 0), prefix

    def cost(self) -> float:
        return self.spent

    async def close(self) -> None:
        for client in self.others.values():
            await client.close()
