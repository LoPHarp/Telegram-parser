"""Requests to the companies other than Anthropic: one question, one answer, and their models."""
import json
from dataclasses import dataclass

import httpx

from .i18n import N_, tr
from .providers import Company, suits

NO_KEY, NO_MONEY, NO_COUNTRY = 401, 402, 451  # codes of AIConfigError with their own words
TIMEOUT = httpx.Timeout(120, connect=15)
BY_SCHEMA = N_("Ответь только одним объектом JSON, без пояснений, строго по этой схеме: {}")


class AIUnavailable(Exception):
    """Temporary: keep the message and try again later."""


class AIBadAnswer(AIUnavailable):
    """The model answered, and was paid, but not in the form the block asked for."""

    def __init__(self, message: str, model: str = "", call=None):
        super().__init__(message)
        self.model, self.call = model, call


class AIConfigError(Exception):
    """Wrong key, wrong model name and the like: retrying will not help."""

    def __init__(self, message: str, code: int = 0, company: str = "anthropic", model: str = ""):
        super().__init__(message)
        self.code, self.company, self.model = code, company, model


@dataclass
class Reply:
    text: str = ""
    refused: bool = False  # a safety check of the company declined
    cut: bool = False  # the answer did not fit
    input: int = 0  # tokens; what came from the cache is counted apart
    output: int = 0  # together with the thinking: it is paid the same
    cache_read: int = 0
    cache_write: int = 0
    cost: float | None = None  # dollars, if the company says it itself


@dataclass
class Found:
    """A model from a company's own list."""

    name: str  # without the company
    prices: dict | None = None


@dataclass
class _Way:
    """How a model is asked. A step down is made when it does not accept what was sent."""

    form: int = 0
    effort: int = 0
    old_limit: bool = False


class Client:
    """Common for all: the key, the errors and the steps down."""

    FORMS: tuple = ("schema", "object", "text")

    def __init__(self, company: Company, key: str, http: httpx.AsyncClient | None = None):
        self.company = company
        self._key = key
        self.http = http or httpx.AsyncClient(timeout=TIMEOUT)
        self._ways: dict[str, _Way] = {}  # by model, learned from the refusals

    async def close(self) -> None:
        await self.http.aclose()

    # --- what differs ---

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._key}"} if self._key else {}

    def _path(self, model: str) -> str:
        return "/chat/completions"

    def _body(self, model: str, system: str, prompt: str, rules: dict | None, limit: int,
              form: str, effort: str | None, way: _Way) -> dict:
        raise NotImplementedError

    def _read(self, data: dict) -> Reply:
        raise NotImplementedError

    async def models(self) -> list[Found]:
        raise NotImplementedError

    # --- a question ---

    async def ask(self, model: str, system: str, prompt: str, rules: dict | None, limit: int,
                  light: bool) -> Reply:
        """rules: a JSON schema of the answer, or None for plain text. light: no thinking."""
        way = self._ways.setdefault(model, _Way())
        efforts = self._efforts(light)
        while True:
            form = self.FORMS[way.form] if rules else "text"
            words = system
            if rules and form != "schema":
                words += "\n" + tr(BY_SCHEMA, json.dumps(rules, ensure_ascii=False),
                                   to="ru" if any("а" <= c <= "я" for c in system) else "en")
            effort = efforts[min(way.effort, len(efforts) - 1)]
            body = self._body(model, words, prompt, rules, limit, form, effort, way)
            response = await self._send("POST", self._path(model), json=body)
            if response.status_code < 400:
                break
            message = _message(response)
            if response.status_code in (400, 404, 422) and self._step_down(
                    way, message, bool(rules), len(efforts)):
                continue
            raise self._error(response.status_code, message, model)
        try:
            data = response.json()
            if "error" in data and not data.get("choices"):  # an error inside a good answer
                raise self._error(int(data["error"].get("code") or 500), _message(response), model)
            return self._read(data)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            raise AIUnavailable(f"{self.company.name}: unexpected answer "
                                f"({type(e).__name__})") from e

    def _efforts(self, light: bool) -> tuple:
        return ("none", "low", None) if light else ("low", None)

    def _step_down(self, way: _Way, message: str, by_fields: bool, efforts: int) -> bool:
        """Changes the way of asking after a refusal. False: nothing more to change."""
        text = message.lower()
        about = lambda *words: any(w in text for w in words)  # noqa: E731
        if by_fields and way.form + 1 < len(self.FORMS) and about(
                "response_format", "responseformat", "responsejson", "json", "schema",
                "no endpoints"):
            way.form += 1
        elif way.effort + 1 < efforts and about("reasoning", "thinking", "effort",
                                                "no endpoints"):
            way.effort += 1
        elif not way.old_limit and about("max_completion_tokens", "max_tokens"):
            way.old_limit = True
        else:
            return False
        return True

    async def _send(self, method: str, path: str, **options) -> httpx.Response:
        try:
            return await self.http.request(method, self.company.url + path,
                                           headers=self._headers(), timeout=TIMEOUT, **options)
        except httpx.HTTPError as e:
            # `from None`: the original error carries the request, and it carries the key
            raise AIUnavailable(f"{self.company.name}: no connection "
                                f"({type(e).__name__})") from None

    def _error(self, status: int, message: str, model: str = "") -> Exception:
        text = message.lower()
        if status == 402 or "credit" in text or any(
                f"insufficient{gap}{word}" in text for gap in "_ " for word in ("quota", "balance",
                                                                                "funds")):
            code = NO_MONEY
        elif "api key not valid" in text or "api_key_invalid" in text:
            code = NO_KEY
        elif "location is not supported" in text or "unsupported_country" in text:
            code = NO_COUNTRY
        elif status in (408, 409, 425, 429) or status >= 500:
            return AIUnavailable(f"{self.company.name}: error {status}")
        else:
            code = status
        # a company may repeat a part of a wrong key in its words: they are not kept
        words = "" if code in (401, 403) else f": {message[:300]}"
        return AIConfigError(f"{self.company.name}: error {status}{words}", code,
                             self.company.id, model)

    async def _list(self, path: str, key: str = "data") -> list[dict]:
        response = await self._send("GET", path)
        if response.status_code >= 400:
            raise self._error(response.status_code, _message(response))
        try:
            return list(response.json()[key])
        except (ValueError, KeyError, TypeError) as e:
            raise AIUnavailable(f"{self.company.name}: unexpected list of models") from e


class Chat(Client):
    """OpenAI's form of requests, which DeepSeek, Grok and OpenRouter understand too."""

    def __init__(self, company, key, http=None):
        super().__init__(company, key, http)
        if company.id == "deepseek":
            self.FORMS = ("object", "text")  # it has no answers by a schema

    def _body(self, model, system, prompt, rules, limit, form, effort, way):
        ours = self.company.id
        body = {"model": model, "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": prompt}]}
        short = ours in ("deepseek", "openrouter") or way.old_limit
        body["max_tokens" if short else "max_completion_tokens"] = limit
        if form == "schema":
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "answer", "strict": True, "schema": rules}}
        elif form == "object":
            body["response_format"] = {"type": "json_object"}
        if ours == "openrouter":
            if effort:
                body["reasoning"] = {"effort": effort}
            # only those who understand the whole request and do not keep strangers' messages
            body["provider"] = {"require_parameters": True, "data_collection": "deny"}
        elif ours == "deepseek" and effort == "none":
            body["thinking"] = {"type": "disabled"}
        elif effort:
            body["reasoning_effort"] = effort
        return body

    def _read(self, data):
        choice, usage = data["choices"][0], data.get("usage") or {}
        message = choice.get("message") or {}
        details = usage.get("prompt_tokens_details") or {}
        read = details.get("cached_tokens") or 0
        write = details.get("cache_write_tokens") or 0
        asked = usage.get("prompt_tokens") or 0
        # some companies count the thinking only in the total
        output = max(usage.get("completion_tokens") or 0, (usage.get("total_tokens") or 0) - asked)
        end = choice.get("finish_reason")
        cost = usage.get("cost") if self.company.id == "openrouter" else None
        return Reply(text=message.get("content") or "",
                     refused=bool(message.get("refusal")) or end == "content_filter",
                     cut=end == "length", input=max(asked - read - write, 0), output=output,
                     cache_read=read, cache_write=write,
                     cost=float(cost) if cost is not None else None)

    async def models(self):
        ours = self.company.id
        if ours == "xai":  # this list has prices: cents for 100 million tokens
            return [Found(m["id"], _grok_prices(m)) for m in
                    await self._list("/language-models", "models") if suits(ours, m["id"])]
        if ours == "openrouter":
            if self._key:
                await self._list("/key")  # the list itself is open to everybody
            return [Found(m["id"], prices) for m in await self._list("/models")
                    if suits(ours, m["id"]) and _answers_by_fields(m)
                    and (prices := router_prices(m))]
        return [Found(m["id"]) for m in await self._list("/models") if suits(ours, m["id"])]


class Gemini(Client):
    """Google's own form: its copy of OpenAI's form counts the thinking wrong."""

    FORMS = ("schema", "old schema", "object", "text")
    REFUSED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}

    def _headers(self):
        return {"x-goog-api-key": self._key}

    def _path(self, model):
        return f"/models/{model}:generateContent"

    def _efforts(self, light):
        return ("minimal", "low", None) if light else ("low", None)

    def _body(self, model, system, prompt, rules, limit, form, effort, way):
        options = {"maxOutputTokens": limit}
        if form == "schema":
            options["responseFormat"] = {"text": {"mimeType": "APPLICATION_JSON",
                                                  "schema": rules}}
        elif form == "old schema":
            options |= {"responseMimeType": "application/json", "responseJsonSchema": rules}
        elif form == "object":
            options["responseMimeType"] = "application/json"
        if effort:
            options["thinkingConfig"] = {"thinkingLevel": effort}
        return {"system_instruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": options}

    def _read(self, data):
        usage = data.get("usageMetadata") or {}
        read = usage.get("cachedContentTokenCount") or 0
        reply = Reply(input=max((usage.get("promptTokenCount") or 0) - read, 0), cache_read=read,
                      output=(usage.get("candidatesTokenCount") or 0)
                      + (usage.get("thoughtsTokenCount") or 0))
        if not data.get("candidates"):
            if not (data.get("promptFeedback") or {}).get("blockReason"):
                raise ValueError("no answer")
            reply.refused = True
            return reply
        first = data["candidates"][0]
        reply.refused = first.get("finishReason") in self.REFUSED
        reply.cut = first.get("finishReason") == "MAX_TOKENS"
        reply.text = "".join(p.get("text") or "" for p in
                             (first.get("content") or {}).get("parts") or ()
                             if not p.get("thought"))
        return reply

    async def models(self):
        names = [(m["name"].removeprefix("models/"), m) for m in
                 await self._list("/models?pageSize=1000", "models")]
        return [Found(name) for name, m in names if suits("google", name)
                and "generateContent" in m.get("supportedGenerationMethods", ["generateContent"])]


def company_client(company: Company, key: str, http: httpx.AsyncClient | None = None) -> Client:
    return (Gemini if company.id == "google" else Chat)(company, key, http)


def _message(response: httpx.Response) -> str:
    """What the company says about an error, with its code: they are told apart by it."""
    try:
        data = response.json()
        if isinstance(data, list):
            data = data[0]
        error = data.get("error", data)
        if isinstance(error, str):
            return f"{error} {data.get('code', '')}".strip()
        parts = [error.get("message"), error.get("code"), error.get("status"), error.get("type")]
        meta = error.get("metadata")
        if isinstance(meta, dict):
            parts.append(meta.get("raw"))
        return " ".join(str(p) for p in parts if p)
    except (ValueError, AttributeError, IndexError):
        return ""


def _grok_prices(m: dict) -> dict | None:
    names = {"input": "prompt_text_token_price", "output": "completion_text_token_price",
             "cache_read": "cached_prompt_text_token_price"}
    prices = {ours: m[theirs] / 10_000 for ours, theirs in names.items()
              if isinstance(m.get(theirs), (int, float))}
    return {"cache_read": prices.get("input", 0)} | prices if {"input", "output"} <= set(
        prices) else None


def router_prices(m: dict) -> dict | None:
    """OpenRouter's prices are texts, in dollars for one token; "-1" means they vary."""
    names = {"input": "prompt", "output": "completion", "cache_read": "input_cache_read",
             "write_5m": "input_cache_write"}
    prices = {}
    for ours, theirs in names.items():
        try:
            prices[ours] = round(float((m.get("pricing") or {})[theirs]) * 1_000_000, 6)
        except (KeyError, TypeError, ValueError):
            continue
    if min(prices.values(), default=-1) < 0 or not {"input", "output"} <= set(prices):
        return None
    return {"cache_read": prices["input"]} | prices


def _answers_by_fields(m: dict) -> bool:
    can = set(m.get("supported_parameters") or ())
    about = m.get("architecture") or {}
    return (bool(can & {"structured_outputs", "response_format"})
            and about.get("output_modalities", ["text"]) == ["text"])
