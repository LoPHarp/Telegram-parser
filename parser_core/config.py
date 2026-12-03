"""Settings from config.json. Secrets are never stored there."""
import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .lists import AD_PATTERNS, KEYWORDS

KEYRING_SERVICE = "TelegramParser"
KEYRING_API_KEY = "anthropic_api_key"
KEYRING_BOT_TOKEN = "bot_token"

DEFAULT_CREW = (
    "Строительная бригада на Кипре. Берёт любые ремонтные, строительные и монтажные работы "
    "любого размера: от мелкого ремонта до дома под ключ."
)


@dataclass
class Config:
    splice_quiet_seconds: int = 25
    splice_max_seconds: int = 300
    min_length: int = 10
    duplicate_hours: int = 24
    short_text_chars: int = 50
    max_links: int = 3  # this many links or more = advertisement
    max_phones: int = 2
    keywords_enabled: bool = True
    keywords: list[str] = field(default_factory=lambda: list(KEYWORDS))
    ad_patterns: list[str] = field(default_factory=lambda: list(AD_PATTERNS))
    crew_description: str = DEFAULT_CREW
    haiku_model: str = "claude-haiku-5-5"
    sonnet_model: str = "claude-sonnet-5-5"
    sonnet_min_confidence: float = 0.5
    bot_chat_id: int | None = None  # where the bot sends cards
    max_photos: int = 5
    # USD per million tokens: input, output, cache read, cache write
    prices: dict = field(default_factory=lambda: {
        "haiku": [0.10, 0.50, 0.01, 0.125],
        "sonnet": [2.00, 10.00, 0.10, 2.50],
    })


def load_config(path: Path | str = "config.json") -> Config:
    path = Path(path)
    if not path.exists():
        return Config()
    data = json.loads(path.read_text(encoding="utf-8"))
    unknown = set(data) - {f.name for f in fields(Config)}
    if unknown:
        raise ValueError(f"Unknown settings in {path}: {', '.join(sorted(unknown))}")
    return Config(**data)


def save_config(config: Config, path: Path | str) -> None:
    Path(path).write_text(
        json.dumps(asdict(config), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def update_config(path: Path | str, **values) -> None:
    """Changes only these settings, so the rest keep following the defaults."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.write_text(json.dumps(data | values, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def get_bot_token() -> str | None:
    import keyring

    return keyring.get_password(KEYRING_SERVICE, KEYRING_BOT_TOKEN)


def set_bot_token(token: str) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, KEYRING_BOT_TOKEN, token)


def get_api_key() -> str | None:
    if key := os.environ.get("ANTHROPIC_API_KEY"):
        return key
    import keyring

    return keyring.get_password(KEYRING_SERVICE, KEYRING_API_KEY)


def set_api_key(key: str) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, KEYRING_API_KEY, key)
