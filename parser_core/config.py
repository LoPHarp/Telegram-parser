"""Settings from config.json. Secrets are never stored there."""
import json
import os
import secrets
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .blocks import Block, default_blocks
from .cards import CardSettings
from .i18n import LANGUAGES, system_language, tr
from .lists import AD_PATTERNS, KEYWORDS

KEYRING_SERVICE = "TelegramParser"
KEYRING_API_KEY = "anthropic_api_key"
KEYRING_BOT_TOKEN = "bot_token"
KEYRING_SESSION = "telegram_session"



def new_bot_id() -> str:
    return secrets.token_hex(4)


@dataclass
class BotConfig:
    """One bot: its own chats, filters, AI chain, card destination and journal."""

    id: str = field(default_factory=new_bot_id)
    name: str = field(default_factory=lambda: tr("Новый бот"))
    active: bool = True
    chats: list[int] = field(default_factory=list)  # chats this bot listens to
    # chat (marked id as text) -> topics to listen to; a chat that is not here: all topics
    topics: dict[str, list[int]] = field(default_factory=dict)
    bot_chat_id: int | None = None  # where the bot sends cards; the token is in Secrets
    bot_username: str = ""  # the Telegram bot, to show which one it is
    bot_chat_title: str = ""  # the chat the cards go to
    bot_thread_id: int | None = None  # the topic, in a group with topics
    bot_topic_title: str = ""
    catch_up: bool = True  # read what arrived while the computer was off
    catch_up_hours: int = 24
    # free filters
    bot_check: bool = True  # drop what other bots write (our own cards are dropped always)
    short_check: bool = True
    min_length: int = 10
    duplicate_check: bool = True
    duplicate_hours: int = 24
    short_text_chars: int = 50
    ad_check: bool = True
    max_links: int = 3  # this many links or more = advertisement
    max_phones: int = 2
    ad_patterns: list[str] = field(default_factory=lambda: list(AD_PATTERNS))
    keywords_enabled: bool = False  # off: any unforeseen word would lose an order
    keywords: list[str] = field(default_factory=lambda: list(KEYWORDS))
    stop_words: list[str] = field(default_factory=list)  # a message with one is ignored
    # the AI chain: each block may stop the message
    blocks: list[Block] = field(default_factory=default_blocks)
    card: CardSettings = field(default_factory=CardSettings)  # how the card looks
    max_photos: int = 5
    # what the author writes or changes after the first message
    watch_changes: bool = True  # follow edits and deletions of the messages
    # ask the AI again when a message was edited or continued: each time costs money
    recheck_changes: bool = False
    splice_max_seconds: int = 300  # later than this it is a new message
    splice_max_messages: int = 5  # the first one included; the rest is «…» in the card

    @property
    def token_key(self) -> str:
        """Name of this bot's token in the system password storage."""
        return f"{KEYRING_BOT_TOKEN}:{self.id}"


# settings of the versions before the blocks: they become the default chain
_OLD_AI = ("crew_description", "haiku_model", "sonnet_model", "sonnet_min_confidence")
# these were the same for all schemes before each scheme got its own
_ONCE_SHARED = {"watch_changes", "recheck_changes", "splice_max_seconds", "splice_max_messages"}
_BOT_FIELDS = ({f.name for f in fields(BotConfig)} - {"id", "name", "active"} - _ONCE_SHARED
               ) | set(_OLD_AI)


def _load_bot(raw: dict) -> BotConfig:
    raw = dict(raw)
    old = {name: raw.pop(name) for name in _OLD_AI if name in raw}
    if isinstance(raw.get("card"), dict):
        raw["card"] = CardSettings(**raw["card"])
    if "blocks" in raw:
        raw["blocks"] = [Block.load(b) for b in raw["blocks"]]
    else:
        raw["blocks"] = default_blocks(
            old.get("crew_description", ""), old.get("haiku_model", "claude-haiku-5-5"),
            old.get("sonnet_model", "claude-sonnet-5-5"), old.get("sonnet_min_confidence", 0.5))
    extra = set(raw) - {f.name for f in fields(BotConfig)}
    if extra:
        raise ValueError(f"Unknown bot settings: {', '.join(sorted(extra))}")
    return BotConfig(**raw)


@dataclass
class Config:
    splice_quiet_seconds: int = 25
    api_id: int | None = None  # from my.telegram.org
    api_hash: str = ""
    language: str = ""  # en, ru, uk or el; empty: not chosen yet, see saved_language
    keep_awake: bool = True  # do not let the computer fall asleep
    animations: bool = True  # the moving background and other quiet movement in the window
    # USD per million tokens by model, as the user corrected them: see providers.DEFAULT_PRICES
    model_prices: dict[str, dict[str, float]] = field(default_factory=dict)
    account_name: str = ""  # the reading account, shown at the top of the window
    bots: list[BotConfig] = field(default_factory=list)
    # set while loading a config of the one-bot version; not saved
    migrated: bool = field(default=False, compare=False, repr=False)

    def bot(self, bot_id: str) -> BotConfig | None:
        return next((b for b in self.bots if b.id == bot_id), None)

    @property
    def first_bot(self) -> BotConfig:
        """For the terminal tools, which work with one bot."""
        return self.bots[0] if self.bots else BotConfig()


def saved_language(path: Path | str) -> str:
    """The chosen language. A new program speaks the computer's language; a config from the
    time before the choice is Russian, as the program was then."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return system_language()
    code = data.get("language", "") if isinstance(data, dict) else ""
    return code if code in LANGUAGES else "ru"


def load_config(path: Path | str = "config.json") -> Config:
    path = Path(path)
    if not path.exists():
        return Config()
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("prices", None)  # spending is no longer counted in the settings
    data.pop("migrated", None)
    migrated = False
    if "bots" not in data:  # the one-bot version kept the bot's settings at the top
        old = {name: data.pop(name) for name in list(data) if name in _BOT_FIELDS}
        data["bots"] = [{"name": "Заказы", **old}] if old else []
        migrated = bool(old)
    shared = {name: data.pop(name) for name in _ONCE_SHARED if name in data}
    data["bots"] = [shared | bot for bot in data["bots"]]  # a scheme's own value wins
    known = {f.name for f in fields(Config)}
    unknown = set(data) - known
    if unknown:
        raise ValueError(f"Unknown settings in {path}: {', '.join(sorted(unknown))}")
    bots = [_load_bot(raw) for raw in data.pop("bots")]
    return Config(**data, bots=bots, migrated=migrated)


def _write_private(path: Path, data: dict) -> None:
    """config.json holds api_id and api_hash: only the owner of the computer may read it."""
    path.touch(mode=0o600)
    path.chmod(0o600)  # no effect on Windows, where the user profile is already private
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_config(config: Config, path: Path | str) -> None:
    data = asdict(config)
    data.pop("migrated")
    _write_private(Path(path), data)


def save_bots(config: Config, path: Path | str) -> None:
    """Writes the bots and leaves the other settings in the file as they are."""
    update_config(path, bots=[asdict(b) for b in config.bots])


def update_config(path: Path | str, **values) -> None:
    """Changes only these settings, so the rest keep following the defaults."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    _write_private(path, data | values)


class Secrets:
    """The system password storage."""

    def get(self, name: str, attempts: int = 3) -> str | None:
        """The storage on Linux sometimes hands back a garbled answer once: ask again."""
        import time

        import keyring

        for attempt in range(attempts):
            try:
                return keyring.get_password(KEYRING_SERVICE, name)
            except (UnicodeDecodeError, OSError):
                if attempt == attempts - 1:
                    raise
                time.sleep(0.2)

    def set(self, name: str, value: str) -> None:
        import keyring

        keyring.set_password(KEYRING_SERVICE, name, value)

    def delete(self, name: str) -> None:
        import keyring
        from keyring.errors import PasswordDeleteError

        try:
            keyring.delete_password(KEYRING_SERVICE, name)
        except PasswordDeleteError:
            pass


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
