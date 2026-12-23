"""The companies whose models a block may ask, and what is known about their models.

A model's full name says whose it is: Claude models go by their own id (claude-haiku-5-5),
the others have the company in front (google:gemini-3.5-flash-lite).
"""
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from .i18n import N_


@dataclass(frozen=True)
class Company:
    id: str
    name: str
    secret: str  # the key's name in the system password storage
    site: str  # where a key is made
    url: str  # where the requests go
    cheap: str  # the pair a new scheme starts with: the first block and the second one
    smart: str
    note: str = ""


COMPANIES = {c.id: c for c in (
    Company("anthropic", "Claude", "anthropic_api_key",
            "https://platform.claude.com/settings/keys", "",
            "claude-haiku-5-5", "claude-sonnet-5-6",
            N_("Модели Haiku, Sonnet и Opus компании Anthropic.")),
    Company("openai", "OpenAI", "openai_api_key",
            "https://platform.openai.com/api-keys", "https://api.openai.com/v1",
            "openai:gpt-6-luna", "openai:gpt-6.1-terra",
            N_("Модели GPT. Подписка ChatGPT сюда не подходит: ключ оплачивается отдельно.")),
    Company("google", "Gemini", "google_api_key",
            "https://aistudio.google.com/apikey",
            "https://generativelanguage.googleapis.com/v1beta",
            "google:gemini-3.5-flash-lite", "google:gemini-3.8-flash",
            N_("Модели Google. На бесплатном тарифе Google может использовать тексты сообщений, "
               "чтобы улучшать свои продукты, и их могут читать люди. На платном такого нет.")),
    Company("deepseek", "DeepSeek", "deepseek_api_key",
            "https://platform.deepseek.com/api_keys", "https://api.deepseek.com",
            "deepseek:deepseek-flash", "deepseek:deepseek-v4-pro",
            N_("Недорогие модели из Китая. По будням в часы пик цена вдвое выше.")),
    Company("xai", "Grok", "xai_api_key",
            "https://console.x.ai", "https://api.grok.com/v1",
            "xai:grok-4.3", "xai:grok-4.7",
            N_("Модели компании xAI.")),
    Company("openrouter", "OpenRouter", "openrouter_api_key",
            "https://openrouter.ai/settings/keys", "https://openrouter.ai/api/v1",
            "openrouter:openai/gpt-6-luna", "openrouter:anthropic/claude-sonnet-5.6",
            N_("Один ключ и один счёт на сотни моделей разных компаний: Mistral, Qwen, Llama "
               "и других.")),
)}


def _claude(cost_in: float, cost_out: float, read: float) -> dict:
    """A cache write costs 1.25 times the input for 5 minutes and 2 times for 1 hour."""
    return {"input": cost_in, "output": cost_out, "cache_read": read,
            "write_5m": cost_in * 1.25, "write_1h": cost_in * 2}


def _plain(cost_in: float, cost_out: float, read: float) -> dict:
    return {"input": cost_in, "output": cost_out, "cache_read": read}


# USD per million tokens. The lists of models and most prices are refreshed from the companies
# themselves (see catalog.py); this is what the program knows without them.
DEFAULT_PRICES = {
    "claude-haiku-5-5": _claude(0.10, 0.50, 0.01),
    "claude-sonnet-5-5": _claude(2.00, 10.00, 0.10),
    "claude-sonnet-5-6": _claude(2.00, 10.00, 0.10),
    "claude-opus-5-5": _claude(4.00, 20.00, 0.20),
    "claude-opus-5-6": _claude(4.00, 20.00, 0.20),
    "openai:gpt-6-luna": _plain(0.10, 0.50, 0.01) | {"write_5m": 0.125},
    "openai:gpt-6.1-terra": _plain(1.00, 5.00, 0.05),
    "openai:gpt-6.2-sol": _plain(2.00, 10.00, 0.10),
    "google:gemini-3.1-flash-lite": _plain(0.25, 1.50, 0.025),
    "google:gemini-3.5-flash-lite": _plain(0.30, 2.50, 0.03),
    "google:gemini-3.8-flash": _plain(1.50, 7.50, 0.15),
    "google:gemini-4-hydrogen": _plain(1.50, 7.50, 0.075),
    "deepseek:deepseek-flash": _plain(0.15, 0.60, 0.003),
    "deepseek:deepseek-v4-pro": _plain(0.66, 1.98, 0.022),
    "xai:grok-4.3": _plain(1.25, 2.50, 0.20),
    "xai:grok-4.7": _plain(2.00, 6.00, 0.50),
    "openrouter:openai/gpt-6-luna": _plain(0.10, 0.50, 0.01),
    "openrouter:anthropic/claude-sonnet-5.6": _plain(2.00, 10.00, 0.10),
}


def split(model: str) -> tuple[str, str]:
    """The company's id and the name the company itself knows the model by."""
    company, colon, bare = model.partition(":")
    if not colon:
        return "anthropic", model
    return company, bare


def company_of(model: str) -> Company | None:
    return COMPANIES.get(split(model)[0])


def full(company: str, bare: str) -> str:
    return bare if company == "anthropic" else f"{company}:{bare}"


def known(model: str) -> bool:
    """Whether a request to it can be made at all."""
    company, bare = split(model)
    return bool(bare) and (bare.startswith("claude-") if company == "anthropic"
                           else company in COMPANIES)


_WORDS = {"gpt": "GPT", "deepseek": "DeepSeek", "glm": "GLM", "oss": "OSS", "ai": "AI"}


def model_name(model: str) -> str:
    """«Haiku 5.5», «GPT-6 Luna», «Gemini 3.5 Flash Lite»."""
    company, bare = split(model)
    if company == "anthropic":
        found = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d+))?", bare)
        if found:
            version = ".".join(n for n in found.groups()[1:] if n)
            return f"{found[1].capitalize()} {version}"
        return bare
    words = [_WORDS.get(w, w[:1].upper() + w[1:]) for w in bare.split("/")[-1].split("-") if w]
    name = " ".join(words).replace("GPT ", "GPT-")
    return f"{name} (OpenRouter)" if company == "openrouter" else name


def with_company(model: str) -> str:
    """«GPT-6 Luna · OpenAI»; «Gemini 3.8 Flash» says it already."""
    name, company = model_name(model), company_of(model)
    return name if company is None or company.name in name else f"{name} · {company.name}"


# small quick models: they are asked without thinking, the way Haiku is
_LIGHT = re.compile(r"haiku|luna|-lite\b|deepseek-flash|-mini\b|-nano\b|-small\b")


def light(model: str) -> bool:
    return bool(_LIGHT.search(split(model)[1]))


# --- which models of a company's own list suit the blocks ---

_OTHER_WORK = re.compile(r"audio|realtime|image|search|codex|transcribe|tts|live|embed|robotics|"
                         r"computer|vision|video|code|latest|preview|exp|moderation|"
                         r"-pro$|-\d{3}$|-\d{4}-\d{2}-\d{2}$|-\d{8}$")
_CURRENT = {  # the family and the oldest version worth offering
    "anthropic": (re.compile(r"claude-[a-z]+-(\d+)(?:-(\d{1,2}))?"), (5, 5)),
    "openai": (re.compile(r"gpt-(\d+)(?:\.(\d+))?(?:-[a-z]+)*"), (6, 0)),
    "google": (re.compile(r"gemini-(\d+)(?:\.(\d+))?(?:-[a-z]+)*"), (3, 0)),
    "xai": (re.compile(r"grok-(\d+)(?:\.(\d+))?(?:-[a-z]+)*"), (4, 3)),
}


def suits(company: str, bare: str) -> bool:
    """A text model that is not outdated. A new one passes without updating the program."""
    if company == "openrouter":
        return "/" in bare and ":" not in bare
    if company == "deepseek":
        return bare.startswith("deepseek-")
    form, oldest = _CURRENT[company]
    found = form.fullmatch(bare)
    if not found or _OTHER_WORK.search(bare) and not (company == "google" and
                                                      bare.endswith("-pro")):
        return False
    return (int(found[1]), int(found[2] or 0)) >= oldest


def rate_now(model: str, moment: float) -> float:
    """DeepSeek takes twice as much at its busy hours: 01-04 and 06-10 UTC on weekdays."""
    if split(model)[0] != "deepseek":
        return 1.0
    now = datetime.fromtimestamp(moment, timezone.utc)
    busy = now.weekday() < 5 and (1 <= now.hour < 4 or 6 <= now.hour < 10)
    return 2.0 if busy else 1.0
