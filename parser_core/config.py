"""Settings from config.json. Secrets are never stored there."""
import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .lists import AD_PATTERNS, KEYWORDS

KEYRING_SERVICE = "TelegramParser"
KEYRING_API_KEY = "anthropic_api_key"
KEYRING_BOT_TOKEN = "bot_token"
KEYRING_SESSION = "telegram_session"

DEFAULT_CREW = (
    "Берём любые ремонтные, строительные и монтажные работы "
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
    keywords_enabled: bool = False  # off: any unforeseen word would lose an order
    keywords: list[str] = field(default_factory=lambda: list(KEYWORDS))
    stop_words: list[str] = field(default_factory=list)  # a message with one is ignored
    ad_patterns: list[str] = field(default_factory=lambda: list(AD_PATTERNS))
    crew_description: str = DEFAULT_CREW
    haiku_model: str = "claude-haiku-5-5"
    sonnet_model: str = "claude-sonnet-5-5"
    sonnet_min_confidence: float = 0.5
    bot_chat_id: int | None = None  # where the bot sends cards
    max_photos: int = 5
    api_id: int | None = None  # from my.telegram.org
    api_hash: str = ""
    chats: list[int] = field(default_factory=list)  # chats to listen to
    catch_up: bool = True  # read what arrived while the computer was off
    catch_up_hours: int = 24
    keep_awake: bool = True  # do not let the computer fall asleep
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


def _write_private(path: Path, data: dict) -> None:
    """config.json holds api_id and api_hash: only the owner of the computer may read it."""
    path.touch(mode=0o600)
    path.chmod(0o600)  # no effect on Windows, where the user profile is already private
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_config(config: Config, path: Path | str) -> None:
    _write_private(Path(path), asdict(config))


def update_config(path: Path | str, **values) -> None:
    """Changes only these settings, so the rest keep following the defaults."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    _write_private(path, data | values)


class Secrets:
    """The system password storage."""

    def get(self, name: str) -> str | None:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, name)

    def set(self, name: str, value: str) -> None:
        import keyring

        keyring.set_password(KEYRING_SERVICE, name, value)


def get_bot_token() -> str | None:
    import keyring

    return keyring.get_password(KEYRING_SERVICE, KEYRING_BOT_TOKEN)


def set_bot_token(token: str) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, KEYRING_BOT_TOKEN, token)


def get_session() -> str | None:
    import keyring

    return keyring.get_password(KEYRING_SERVICE, KEYRING_SESSION)


def set_session(session: str) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, KEYRING_SESSION, session)


def get_api_key() -> str | None:
    if key := os.environ.get("ANTHROPIC_API_KEY"):
        return key
    import keyring

    return keyring.get_password(KEYRING_SERVICE, KEYRING_API_KEY)


def set_api_key(key: str) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, KEYRING_API_KEY, key)
