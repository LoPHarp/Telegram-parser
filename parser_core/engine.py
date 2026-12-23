"""Everything the window needs: runs the core and answers simple questions.

All methods run in the core's event loop. `emit(kind, data)` tells the window what happened.
One Telegram account reads the chats of all bots; each bot has its own funnel, card
destination and journal.
"""
import asyncio
import json
import logging
import time
from dataclasses import asdict
from pathlib import Path

import anthropic
from telethon.errors import AuthKeyError, UnauthorizedError

from .account import check_api, qr_login
from . import stats
from .ai import (
    AI,
    CACHE_MODES,
    PRICE_NAMES,
    AIBadAnswer,
    AIConfigError,
    AIUnavailable,
    is_claude,
    prices_for,
)
from .blocks import (
    KINDS,
    OPERATORS,
    Block,
    default_blocks,
    estimate_cost,
    passes,
    render_prompt,
    sample_values,
)
from .bot import Bot, BotError, BotUnavailable
from .bot_setup import bot_username, greet, writers
from .buttons import Buttons
from .cards import RECHECK_NOTE, CardSettings
from .catalog import Catalog
from .clients import NO_COUNTRY, NO_KEY, NO_MONEY, Found, company_client
from .config import (
    KEYRING_BOT_TOKEN,
    KEYRING_SESSION,
    BotConfig,
    Secrets,
    load_config,
    save_bots,
    save_config,
    update_config,
)
from .delivery import Outbox
from .export import export
from .filters import Filters
from .i18n import LANGUAGES, N_, language, set_language, tr
from .live import BotRun, Live, LoginLost, NoChats, _bare, _pack
from .models import Group
from .pipeline import REASONS, Pipeline
from .providers import COMPANIES, company_of, known, model_name, suits
from .splicer import Splicer
from .state import State
from .telegram import TelegramSource, make_client

log = logging.getLogger(__name__)
CONNECT_PATIENCE = 10  # seconds before "connecting" becomes "no connection"
RETRY_PAUSE = 15
EXPORT_PAUSE = 300
RECHECK_DAYS = (1, 14)
NOT_WORKING = N_("Перепроверка работает, когда схема включена, к ней подключён бот, выбраны чаты "
                 "и программа на связи с Telegram.")

# settings of a bot that the window may change
BOT_SETTINGS = {
    "watch_changes", "recheck_changes", "splice_max_seconds", "splice_max_messages",
    "name", "active", "catch_up", "catch_up_hours", "bot_check", "short_check", "min_length",
    "duplicate_check", "ad_check", "keywords_enabled", "keywords", "stop_words",
}


class UserError(Exception):
    """The text is shown to the user as is."""


def make_ai(keys: dict[str, str]) -> AI:
    """keys: by the company's id, only those that the user has given."""
    claude = anthropic.AsyncAnthropic(api_key=keys["anthropic"]) if "anthropic" in keys else None
    return AI(claude, others={name: company_client(COMPANIES[name], key)
                              for name, key in keys.items() if name != "anthropic"})


def explain_ai(error: AIConfigError) -> tuple:
    """A text for tr() and its values."""
    text, company = str(error).lower(), COMPANIES[error.company].name
    if "credit" in text or "billing" in text or error.code == NO_MONEY:
        return (N_("На счёте {} закончились деньги. Заказы подождут пополнения."), company)
    if error.code in (NO_KEY, 403):
        return (N_("Ключ {} не подходит. Проверьте его в общих настройках."), company)
    if error.code == NO_COUNTRY:
        return (N_("{} не работает в вашей стране. Выберите в блоке модель другой компании."),
                company)
    if error.model and error.code in (400, 404, 422):
        return (N_("Модель {} не принимает запросы. Выберите в блоке другую."),
                model_name(error.model))
    return (N_("{} не принимает запросы. Заказы подождут, программа повторит сама."), company)


class Engine:
    def __init__(self, config_path: Path, db_path: Path, emit=lambda kind, data=None: None,
                 secrets=None, client_factory=make_client, bot_factory=Bot, ai_factory=make_ai,
                 source_factory=TelegramSource):
        self.config_path = config_path
        self.config = load_config(config_path)
        self.db_path = db_path
        self.emit = emit
        self.secrets = secrets or Secrets()
        self.client_factory = client_factory
        self.bot_factory = bot_factory
        self.ai_factory = ai_factory
        self.catalog = Catalog(config_path.parent / "models.json")
        self.source_factory = source_factory
        self.status = "connecting"  # connecting, working, idle, offline, login_lost, setup
        self.problems: dict[str, tuple] = {}  # "ai", "chats", "bot:<id>" -> a text and its values
        self.last_message: int | None = None
        self.live: Live | None = None
        self.outboxes: dict[str, Outbox] = {}  # by bot id, for the whole life of the engine
        self.state: State | None = None
        self._wake = asyncio.Event()
        self._reader: asyncio.Task | None = None
        self._buttons: list[asyncio.Task] = []
        self._setup: asyncio.Task | None = None  # QR login or bot connection in progress
        self._password: asyncio.Future | None = None
        self._bot_setup: Bot | None = None
        self._setup_bot_id = ""
        self._new_token = ""
        self._new_username = ""
        # (chat, topic) -> (chat name, topic name): who wrote to the bot being connected
        self._chat_titles: dict[tuple, tuple[str, str]] = {}
        self._quitting = False
        self.export_folder = db_path.parent / "journal"
        self._exporter: asyncio.Task | None = None
        self._export_lock = asyncio.Lock()
        self._changed_since_export = True
        self._found: tuple[str, list[Group]] | None = None  # messages found for a recheck
        self._recheck: asyncio.Task | None = None

    # --- life cycle ---

    async def open(self) -> None:
        self.state = State(self.db_path, keep_payload=True)
        if self.config.migrated:
            self._migrate()
        for bot in self.config.bots:
            self._connect_outbox(bot)
        self._restart_buttons()
        self._reader = asyncio.create_task(self._read_forever())
        self._exporter = asyncio.create_task(self._export_forever())

    def _migrate(self) -> None:
        """The one-bot version becomes its first bot: token, journal and cards move to it."""
        bot = self.config.bots[0]
        if token := self.secrets.get(KEYRING_BOT_TOKEN):
            self.secrets.set(bot.token_key, token)
        self.state.adopt(bot.id)
        self.state.commit()
        save_config(self.config, self.config_path)
        self.config.migrated = False

    async def close(self) -> None:
        self._quitting = True
        if self.live:
            self.live.stopping = True  # let the message in work finish
            await asyncio.wait([self._reader], timeout=4)
        for task in (self._setup, self._reader, self._exporter, self._recheck, *self._buttons):
            await _cancel(task)
        await self._export()
        bots = {id(o.bot): o.bot for o in self.outboxes.values() if o.bot}
        for bot in (self._bot_setup, *bots.values()):
            if bot:
                await bot.close()
        self.state.close()

    def _set_status(self, status: str) -> None:
        if status != self.status:
            self.status = status
            self.emit("status")

    def _set_problem(self, name: str, text: str | None, *values) -> None:
        problem = (text, *values) if text else None
        if self.problems.get(name) == problem:
            return
        self.problems.pop(name, None)
        if problem:
            self.problems[name] = problem
        self.emit("status")

    # --- bots ---

    def _bot(self, bot_id: str) -> BotConfig:
        bot = self.config.bot(bot_id)
        if bot is None:
            raise UserError(tr("Этой схемы уже нет."))
        return bot

    def _has_destination(self, bot: BotConfig) -> bool:
        return bot.bot_chat_id is not None and bool(self.secrets.get(bot.token_key))

    def _runnable(self, bot: BotConfig) -> bool:
        return bot.active and bool(bot.chats) and self._has_destination(bot)

    def _save_bots(self) -> None:
        save_bots(self.config, self.config_path)

    async def add_bot(self, name: str) -> str:
        name = " ".join(name.split())
        if not name:
            raise UserError(tr("Напишите название схемы."))
        first = self._first_company()
        bot = BotConfig(name=name[:60], blocks=default_blocks("", first.cheap, first.smart))
        self.config.bots.append(bot)
        self._save_bots()
        self._connect_outbox(bot)
        self.emit("bots")
        return bot.id

    async def delete_bot(self, bot_id: str) -> None:
        bot = self._bot(bot_id)
        self.config.bots.remove(bot)
        self._save_bots()
        self._drop_secret(bot.token_key)
        self.state.forget_bot(bot_id)
        self.state.commit()
        outbox = self.outboxes.pop(bot_id, None)
        self._set_problem(f"bot:{bot_id}", None)
        self._restart_buttons()
        await self._restart_reading()
        if outbox and outbox.bot and all(o.bot is not outbox.bot for o in self.outboxes.values()):
            await outbox.bot.close()
        self.emit("bots")

    async def bot(self, bot_id: str) -> dict:
        b = self._bot(bot_id)
        return {
            "id": b.id, "name": b.name, "active": b.active, "chats": len(b.chats),
            "catch_up": b.catch_up, "catch_up_hours": b.catch_up_hours,
            "bot_check": b.bot_check, "short_check": b.short_check, "min_length": b.min_length,
            "duplicate_check": b.duplicate_check, "ad_check": b.ad_check,
            "keywords_enabled": b.keywords_enabled, "keywords": list(b.keywords),
            "stop_words": list(b.stop_words), "blocks": [x.dump() for x in b.blocks],
            "card": asdict(b.card),
            "watch_changes": b.watch_changes, "recheck_changes": b.recheck_changes,
            "splice_max_seconds": b.splice_max_seconds,
            "splice_max_messages": b.splice_max_messages,
            "has_bot": self._has_destination(b), "destination": self._describe(b),
            "sent": self.state.counts(bot_id=b.id)["sent"],
            "new_model": self._first_company().cheap,  # for a block that is just added
        }

    def _describe(self, bot: BotConfig) -> str:
        """Which Telegram bot and chat a scheme sends to, in words."""
        if not self._has_destination(bot):
            return ""
        who = f"@{bot.bot_username}" if bot.bot_username else tr("бот Telegram")
        if bot.bot_chat_title:
            who += tr(", чат «{}»", bot.bot_chat_title)
        if bot.bot_thread_id:
            who += tr(", тема «{}»", bot.bot_topic_title or tr("без названия"))
        return who

    async def destinations(self, bot_id: str) -> list[dict]:
        """Telegram bots of the other schemes that this one can use too."""
        mine = self._bot(bot_id)
        seen, found = set(), []
        token = self.secrets.get(mine.token_key) if self._has_destination(mine) else None
        for other in self.config.bots:
            if other.id == bot_id or not self._has_destination(other):
                continue
            place = (self.secrets.get(other.token_key), other.bot_chat_id, other.bot_thread_id)
            if place in seen or place == (token, mine.bot_chat_id, mine.bot_thread_id):
                continue
            seen.add(place)
            found.append({"id": other.id, "text": tr("{} (как в «{}»)", self._describe(other),
                                                     other.name)})
        return found

    async def use_destination(self, bot_id: str, from_id: str) -> None:
        """This scheme sends its cards with the same Telegram bot to the same chat."""
        bot, source = self._bot(bot_id), self._bot(from_id)
        if not self._has_destination(source):
            raise UserError(tr("У той схемы бот не подключён."))
        was_runnable = self._runnable(bot)
        self.secrets.set(bot.token_key, self.secrets.get(source.token_key))
        bot.bot_chat_id = source.bot_chat_id
        bot.bot_username, bot.bot_chat_title = source.bot_username, source.bot_chat_title
        bot.bot_thread_id, bot.bot_topic_title = source.bot_thread_id, source.bot_topic_title
        self._save_bots()
        old = self.outboxes[bot.id].bot
        self.outboxes[bot.id].bot = None
        self._connect_outbox(bot)
        self._refresh_own_bots()
        self._set_problem(f"bot:{bot.id}", None)
        self._restart_buttons()
        if self._runnable(bot) != was_runnable:
            await self._restart_reading()
        self.emit("bots")
        if old and all(o.bot is not old for o in self.outboxes.values()):
            await old.close()

    async def set_blocks(self, bot_id: str, blocks: list[dict]) -> None:
        """Saves the whole AI chain of a scheme; it works from the next message on."""
        bot = self._bot(bot_id)
        loaded = [_valid_block(Block.load(raw), number)
                  for number, raw in enumerate(blocks, 1)]
        before = {b.model for b in bot.blocks}
        for block in loaded:
            company = company_of(block.model)
            if block.model not in before and not self.secrets.get(company.secret):
                raise UserError(tr("Чтобы выбрать {}, сначала добавьте ключ {} в общих настройках.",
                                   model_name(block.model), company.name))
        bot.blocks[:] = loaded  # the running funnel holds this very list
        self._save_bots()
        self.emit("bots")

    async def set_card(self, bot_id: str, values: dict) -> None:
        """Saves how the scheme's card looks: the template and what goes above it."""
        bot = self._bot(bot_id)
        card = CardSettings(**{**asdict(bot.card), **values})
        if not card.template.strip():
            raise UserError(tr("Напишите, что будет в карточке."))
        bot.card = card  # the outbox reads it from the scheme on every card
        self._save_bots()
        self.emit("bots")

    async def update_bot(self, bot_id: str, values: dict) -> None:
        """Saves a bot's settings; they work from the next message on."""
        bot = self._bot(bot_id)
        if unknown := set(values) - BOT_SETTINGS:
            raise ValueError(f"not a bot setting: {', '.join(sorted(unknown))}")
        if "name" in values:
            values["name"] = " ".join(str(values["name"]).split())[:60]
            if not values["name"]:
                raise UserError(tr("Название не может быть пустым."))
        if not 60 <= values.get("splice_max_seconds", 60) <= 3600:
            raise UserError(tr("Время для дописанных сообщений: от 1 до 60 минут."))
        if not 1 <= values.get("splice_max_messages", 1) <= 20:
            raise UserError(tr("Сообщений в одной карточке: от 1 до 20."))
        before = bot.active
        for name, value in values.items():
            setattr(bot, name, value)
        self._save_bots()
        if self.live and (run := self.live.bots.get(bot_id)) and {
                "keywords", "stop_words"} & set(values):
            run.pipeline.filters.reload()
        if self.live and "watch_changes" in values:
            self.live.watch_changed()
        if bot.active != before:
            await self._restart_reading()
        self.emit("bots")

    # --- reading ---

    def _basics_ready(self) -> bool:
        return bool(self.config.api_id and self.config.api_hash
                    and self.secrets.get(KEYRING_SESSION) and self._keys())

    def _keys(self) -> dict[str, str]:
        """The saved keys by company."""
        found = {name: self.secrets.get(c.secret) for name, c in COMPANIES.items()}
        return {name: key for name, key in found.items() if key}

    def _first_company(self):
        """Whose models a new scheme starts with: Claude, or the one the user has a key for."""
        keys = self._keys()
        return COMPANIES[next(iter(keys), "anthropic")]

    def _no_key(self, bot: BotConfig) -> str:
        """The company that a scheme's chain needs and the user has not given a key for."""
        for block in bot.blocks:
            if not self.secrets.get(company_of(block.model).secret):
                return company_of(block.model).name
        return ""

    def _prices(self) -> dict[str, dict]:
        """What is known from the lists, corrected by the user."""
        table = self.catalog.prices()
        for model, own in self.config.model_prices.items():
            table[model] = table.get(model, {}) | own
        return table

    def _hand_out_prices(self) -> None:
        """The schemes at work count by the new prices from the next message on."""
        prices = self._prices()
        for run in self.live.bots.values() if self.live else ():
            if run.pipeline.ai is not None:
                run.pipeline.ai.prices = prices

    async def _read_forever(self) -> None:
        while not self._quitting:
            self._wake.clear()
            wait: float | None = None  # seconds before the next try; None = until woken
            if not self._basics_ready():
                self._set_status("setup")
            elif not any(self._runnable(b) for b in self.config.bots):
                self._set_status("idle")
            else:
                try:
                    await self._read_once()
                    wait = 0
                except (LoginLost, UnauthorizedError, AuthKeyError):
                    self._set_status("login_lost")
                except NoChats:
                    self._set_problem("chats", N_("Выбранных чатов больше нет в аккаунте. "
                                                  "Выберите другие."))
                    self._set_status("working")
                    wait = 600
                except (ConnectionError, OSError):
                    self._set_status("offline")
                    wait = RETRY_PAUSE
                except Exception:
                    log.exception("reading stopped, will be restarted")
                    self._set_status("offline")
                    wait = RETRY_PAUSE
            if not self._quitting:
                try:
                    await asyncio.wait_for(self._wake.wait(), wait)
                except asyncio.TimeoutError:
                    pass

    async def _read_once(self) -> None:
        self._set_status("connecting")
        client = self.client_factory(self.config, self.secrets.get(KEYRING_SESSION))
        ai = self.ai_factory(self._keys())
        ai.prices = self._prices()
        runs = [BotRun(b, Pipeline(b, self.state, ai), self.outboxes[b.id])
                for b in self.config.bots if self._runnable(b)]
        own = self._own_bots()
        for run in runs:
            run.pipeline.filters.own_authors = own
        try:
            await self._connect(client)
            source = self.source_factory(client)
            if not await source.logged_in():
                raise LoginLost("login lost")
            name = await source.account_name()
            if name != self.config.account_name:
                self.config.account_name = name
                update_config(self.config_path, account_name=name)
                self.emit("status")
            self.live = Live(self.config, self.state, source, runs,
                             say=lambda text: None, on_event=self._on_live_event)
            await self.live.run()
        finally:
            self.live = None
            await client.disconnect()
            await ai.close()

    async def _connect(self, client) -> None:
        task = asyncio.ensure_future(client.connect())
        try:
            done, _ = await asyncio.wait([task], timeout=CONNECT_PATIENCE)
            if not done:
                self._set_status("offline")
            await task
        finally:
            task.cancel()

    def _on_live_event(self, kind: str, data=None) -> None:
        if kind == "online":
            self._set_problem("chats", None)
            self._set_status("working")
        elif kind == "offline":
            self._set_status("offline")
        elif kind == "message":
            self.last_message = max(self.last_message or 0, data)
            self.emit("message")
        elif kind == "decision":
            _, reason = data
            if reason == "pending_ai" and "ai" not in self.problems:
                self._set_problem("ai", N_("Проверка сообщений временно недоступна. "
                                           "Программа повторит сама."))
            self._journal_changed()
        elif kind == "ok":
            self._set_problem(data, None)
        elif kind == "problem":
            name, error = data
            if name == "ai":
                self._set_problem("ai", *explain_ai(error))
            elif name == "form":
                self._set_problem("ai", N_("Модель {} отвечает не по форме, сообщения ждут. "
                                           "Выберите в блоке другую."), model_name(error))
            else:
                bot_id, _ = error
                self._set_problem(f"bot:{bot_id}", N_("Бот не смог прислать заказ. "
                                                      "Подключите его заново в настройках схемы."))

    async def _restart_reading(self) -> None:
        """Lets the message in work finish; the loop then starts again with new settings."""
        if self.live:
            self.live.stopping = True
        elif self._reader:
            self._reader.cancel()
            await asyncio.wait([self._reader])
            self._reader = asyncio.create_task(self._read_forever())
        self._wake.set()

    # --- cards and the buttons under them ---

    def _own_bots(self) -> set[str]:
        """Authors that are our own Telegram bots: their cards must never be read back."""
        found = set()
        for bot in self.config.bots:
            token = self.secrets.get(bot.token_key) if bot.bot_chat_id is not None else None
            if token and token.split(":")[0].isdigit():
                found.add(f"user{token.split(':')[0]}")
        return found

    def _refresh_own_bots(self) -> None:
        if self.live:
            own = self._own_bots()
            for run in self.live.bots.values():
                run.pipeline.filters.own_authors = own

    def _connect_outbox(self, bot: BotConfig) -> None:
        outbox = self.outboxes.get(bot.id)
        if outbox is None:
            outbox = self.outboxes[bot.id] = Outbox(None, self.state, 0, bot.max_photos, bot.id,
                                                    bot)
        if self._has_destination(bot):
            token = self.secrets.get(bot.token_key)
            # bots that share a token share the connection
            same = next((o.bot for i, o in self.outboxes.items() if i != bot.id and o.bot
                         and self.secrets.get(self._bot(i).token_key) == token), None)
            outbox.bot = same or self.bot_factory(token)
            outbox.chat_id = bot.bot_chat_id

    def _restart_buttons(self) -> None:
        for task in self._buttons:
            task.cancel()
        by_token: dict[str, list[BotConfig]] = {}
        for bot in self.config.bots:
            if self._has_destination(bot):
                by_token.setdefault(self.secrets.get(bot.token_key), []).append(bot)
        self._buttons = [asyncio.create_task(self._buttons_forever(bots))
                         for bots in by_token.values()]

    async def _buttons_forever(self, bots: list[BotConfig]) -> None:
        outboxes = [self.outboxes[b.id] for b in bots]
        ids = {b.id for b in bots}

        def chat_for(bot_id: str) -> int | None:
            bot = self.config.bot(bot_id)
            return bot.bot_chat_id if bot and bot_id in ids else None

        def problem(text: str | None) -> None:
            for bot in bots:
                self._set_problem(f"bot:{bot.id}", text)

        buttons = Buttons(outboxes[0].bot, self.state, chat_for, outboxes,
                          on_mark=lambda card, kind: self._journal_changed(),
                          on_poll=lambda: problem(None))
        while True:
            try:
                await buttons.listen()
            except BotError as e:
                problem(N_("Этим ботом пользуется другая запущенная программа.") if e.code == 409
                        else N_("Бот не работает. Подключите его заново в настройках схемы."))
            except Exception:
                log.exception("buttons stopped, will be restarted")
            await asyncio.sleep(RETRY_PAUSE)

    # --- what the window shows ---

    async def home(self) -> dict:
        bots = []
        for b in self.config.bots:
            if not self._has_destination(b):
                problem = tr("Бот не подключён")
            elif not b.chats:
                problem = tr("Не выбраны чаты")
            elif company := self._no_key(b):
                problem = tr("Нет ключа {}", company)
            else:
                problem = tr(*self.problems.get(f"bot:{b.id}", ("",)))
            counts = self.state.counts(bot_id=b.id)
            bots.append({"id": b.id, "name": b.name, "active": b.active, "chats": len(b.chats),
                         "sent": counts["sent"], "read": counts["read"], "problem": problem,
                         "working": self._runnable(b) and self.status == "working"
                         and not problem})
        general = [tr(*problem) for name, problem in self.problems.items()
                   if not name.startswith("bot:")]
        return {"status": self.status, "account": self.config.account_name,
                "problem": general[0] if general else "", "last_message": self.last_message,
                "bots": bots}

    async def journal(self, bot_id: str, kind: str = "all",
                      before: int | None = None) -> list[dict]:
        return [_entry(row) for row in self.state.entries(kind, before, bot_id=bot_id)]

    async def journal_counts(self, bot_id: str) -> dict[str, int]:
        """How many messages each journal tab holds, all time."""
        counts = self.state.counts(bot_id=bot_id)
        return {"all": counts["read"], "orders": counts["sent"], "dropped": counts["dropped"]}

    async def was_order(self, journal_id: int) -> bool:
        """Sends the card and remembers the example. False if it will be sent later."""
        row = self.state.entry(journal_id)
        if not row or row["corrected"] or not row["payload"]:
            raise UserError(tr("Это сообщение слишком старое, карточку уже не сделать."))
        bot = self.config.bot(row["bot_id"])
        if bot is None:
            raise UserError(tr("Этой схемы уже нет."))
        if not self._has_destination(bot):
            raise UserError(tr("Сначала подключите бота в настройках схемы."))
        group = Group.unpack(row["payload"])
        title = " ".join(group.text.split())
        title = title[:57] + "…" if len(title) > 58 else title
        self.state.correct(journal_id)
        try:
            sent = await self.outboxes[bot.id].deliver(group, title, mark="yes",
                                                       journal_id=journal_id)
        except BotError as e:
            raise UserError(tr("Бот не смог прислать заказ. Подключите его заново.")) from e
        self._journal_changed()
        return sent

    # --- checking the last days again ---

    def _working_run(self, bot_id: str) -> BotRun:
        self._bot(bot_id)
        run = self.live.bots.get(bot_id) if self.live and self.status == "working" else None
        if run is None:
            raise UserError(tr(NOT_WORKING))
        return run

    async def recheck_find(self, bot_id: str, days: int) -> dict:
        """Reads the scheme's chats for the last days. Nothing is paid yet.

        Messages this scheme already sent a card for are left out.
        """
        run = self._working_run(bot_id)
        if self._recheck and not self._recheck.done():
            raise UserError(tr("Перепроверка уже идёт."))
        days = min(max(int(days), RECHECK_DAYS[0]), RECHECK_DAYS[1])
        since = time.time() - days * 86400
        chats = [c for c in self.live.chats if c.id in run.config.chats]
        messages = []
        for number, chat in enumerate(chats):
            if number:
                await asyncio.sleep(1)  # Telegram dislikes many requests at once
            messages += await self.live.source.messages_after(chat, 0, since)
        splicer = Splicer(self.config.splice_quiet_seconds, run.config.splice_max_seconds,
                          run.config.splice_max_messages)
        groups = []
        for message in sorted(messages, key=lambda m: m.date):
            groups += splicer.add(message)
        groups += splicer.flush_all()
        sent = self.state.sent_keys(bot_id)
        groups = [g for g in groups if (g.first.chat_id, json.dumps(g.msg_ids)) not in sent]
        scratch = State()  # counting must not mark anything as seen
        for row in self.state.blocked():
            scratch.block(row["author_id"])
        filters = Filters(run.config, scratch)
        passing = [g for g in groups if filters.check(g) is None]
        scratch.close()
        average = sum(len(g.text) for g in passing) // len(passing) if passing else 0
        self._found = (bot_id, groups)
        return {"messages": len(messages), "chats": len(chats), "groups": len(groups),
                "to_ai": len(passing), "days": days,
                "cost": estimate_cost(run.config.blocks, len(passing), average,
                                      self._prices())}

    async def recheck_start(self, bot_id: str) -> None:
        """Runs the found messages through the scheme. Emits "recheck" with the progress."""
        if not self._found or self._found[0] != bot_id:
            raise UserError(tr("Сначала найдите сообщения."))
        self._working_run(bot_id)
        if self._recheck and not self._recheck.done():
            raise UserError(tr("Перепроверка уже идёт."))
        groups, self._found = self._found[1], None
        self._recheck = asyncio.create_task(self._recheck_all(bot_id, groups))

    async def recheck_stop(self) -> None:
        await _cancel(self._recheck)

    async def _recheck_all(self, bot_id: str, groups: list[Group]) -> None:
        done = sent = 0
        progress = {"bot": bot_id, "total": len(groups), "finished": False, "error": ""}
        try:
            for group in groups:
                run = self.live.bots.get(bot_id) if self.live else None
                if run is None:
                    progress["error"] = tr(
                        "Связь с Telegram прервалась. Запустите перепроверку снова."
                    )
                    break
                decision = await run.pipeline.process(group)
                if decision.reason == "pending_ai":
                    self.state.add_retry(_pack(group, False), int(time.time()) + 60,
                                         decision.journal_id, bot_id)
                elif decision.reason == "sent":
                    files = await self.live._attachments(run, group, {})
                    await run.outbox.deliver(group, decision.detail, files, RECHECK_NOTE,
                                             extra=decision.values,
                                             journal_id=decision.journal_id)
                    sent += 1
                self.state.commit()
                done += 1
                self._journal_changed()
                self.emit("recheck", progress | {"done": done, "sent": sent})
        except AIConfigError as e:
            progress["error"] = tr(*explain_ai(e))
        except BotError:
            progress["error"] = tr(
                "Бот не смог прислать карточку. Проверьте его в настройках схемы."
            )
        except asyncio.CancelledError:
            progress["error"] = tr("Остановлено.")
            self.emit("recheck", progress | {"done": done, "sent": sent, "finished": True})
            raise
        except Exception:
            log.exception("recheck stopped")
            progress["error"] = tr("Что-то пошло не так. Попробуйте ещё раз.")
        self.emit("recheck", progress | {"done": done, "sent": sent, "finished": True})

    # --- journal files ---

    def _journal_changed(self) -> None:
        self._changed_since_export = True
        self.emit("decision")

    async def _export_forever(self) -> None:
        while True:
            await self._export()
            await asyncio.sleep(EXPORT_PAUSE)

    async def _export(self) -> bool:
        async with self._export_lock:
            if not self._changed_since_export:
                return True
            self._changed_since_export = False
            self.state.commit()
            names = {b.id: b.name for b in self.config.bots}
            try:
                await asyncio.to_thread(export, self.db_path, self.export_folder, names)
                return True
            except Exception:  # for example, a file is open in another program
                log.exception("journal files were not written")
                self._changed_since_export = True
                return False

    async def export_now(self) -> str:
        """Brings the files up to date; returns their folder."""
        if not await self._export():
            raise UserError(tr("Не получилось сохранить файлы. Если какой-то из них открыт, "
                               "закройте его."))
        return str(self.export_folder)

    # --- general settings ---

    async def setup_state(self) -> dict:
        """What is already configured: the first-run wizard skips the finished steps."""
        return {
            "api": bool(self.config.api_id and self.config.api_hash),
            "login": bool(self.secrets.get(KEYRING_SESSION)),
            "key": bool(self._keys()),
            "bot": bool(self.config.bots),
        }

    async def settings(self) -> dict:
        return {
            "language": language(),
            "keep_awake": self.config.keep_awake, "animations": self.config.animations,
            "account": self.config.account_name,
            "blacklist": [(r["author_id"], r["author_name"] or tr("Без имени"))
                          for r in self.state.blocked()],
            "keys": [COMPANIES[name].name for name in self._keys()],
        }

    async def update(self, values: dict) -> None:
        """Saves general settings."""
        if unknown := set(values) - {"keep_awake", "animations"}:
            raise ValueError(f"not a general setting: {', '.join(sorted(unknown))}")
        update_config(self.config_path, **values)
        for name, value in values.items():
            setattr(self.config, name, value)

    async def set_language(self, code: str) -> None:
        """The window's language and the cards'. Schemes and the journal stay as they are."""
        if code not in LANGUAGES:
            raise ValueError(f"unknown language: {code}")
        set_language(code)
        self.config.language = code
        update_config(self.config_path, language=code)

    # --- statistics, prices and the cache ---

    async def stats(self, period: str = "all", bot_id: str | None = None) -> dict:
        """By model, by time and what the edits cost. period: "today", "week" or "all"."""
        now = time.time()
        since = stats.since_of(period, now)
        calls = self.state.calls(since, bot_id=bot_id)
        every = self.state.calls(0, bot_id=bot_id)  # the totals by day and week need all
        # the journal is older than the log of calls: compare only what both of them cover
        first = every[0]["ts"] if every else None
        early = first is not None and first > since
        counts = self.state.counts(first if early else since, bot_id)
        models = []
        for row in stats.by_model(calls):
            times = [r["ts"] for r in every if r["model"] == row["model"]]
            chosen = [r["ts"] for r in calls if r["model"] == row["model"]]
            models.append(row | {"per_hour": stats.per_hour(chosen, now),
                                 "totals": stats.totals(times, now),
                                 "gaps": stats.gaps(chosen)})
        changes = stats.rechecks(self.state.changes(since, bot_id), calls)
        return {"period": period, "received": counts["read"], "sent": counts["sent"],
                "dropped": counts["dropped"], "models": models, "rechecks": changes,
                "checked": stats.checked(calls), "cost": sum(m["cost"] for m in models),
                "counted_from": first if early else None,
                "recheck_on": any(b.recheck_changes for b in self.config.bots)}

    async def timeline(self, period: str, view: dict | None = None) -> dict:
        """Calls and money by time. view: what a click opened; None: the whole period."""
        if view is None:
            first = next(iter(self.state.calls(0)), None)
            view = stats.root_view(period, first and first["ts"], time.time())
        return stats.timeline(self.state.calls(view["start"], stats.view_end(view)), view)

    async def cache_advice(self) -> list[dict]:
        """For each model that was asked in the last week: whether a cache pays off."""
        now = time.time()
        rows = self.state.calls(int(now) - 7 * 86400)
        result = []
        prices = self._prices()
        for model in sorted({r["model"] for r in rows}, key=stats.order):
            if not is_claude(model) or prices_for(model, prices) is None:
                continue  # the other companies keep their cache by themselves
            mine = [r for r in rows if r["model"] == model]
            result.append(stats.cache_advice(mine, now, prices)
                          | {"name": model_name(model)})
        return result

    async def prices(self) -> dict:
        """USD per million tokens of the models at work, as they are counted now."""
        table = self._prices()
        used = {b.model for bot in self.config.bots for b in bot.blocks}
        used |= {r["model"] for r in self.state.calls(int(time.time()) - 30 * 86400)}
        return {"names": {key: tr(name) for key, name in PRICE_NAMES.items()}, "models": {
            model: {"name": model_name(model), "claude": is_claude(model),
                    **(prices_for(model, table) or {})}
            for model in sorted(used, key=stats.order)}}

    async def set_prices(self, model: str, values: dict) -> None:
        if not known(model):
            raise ValueError(f"unknown model: {model}")
        clean = {}
        for name, value in values.items():
            if name not in PRICE_NAMES:
                raise ValueError(f"unknown price: {name}")
            if not str(value).strip():
                continue  # not known, and the user does not know it either
            try:
                number = float(str(value).replace(",", ".").replace("$", "").strip())
            except ValueError:
                raise UserError(
                    tr("«{}»: нужно число, например 0.10.", tr(PRICE_NAMES[name]))
                ) from None
            if not 0 <= number < 10_000:
                raise UserError(tr("«{}»: такой цены не бывает.", tr(PRICE_NAMES[name])))
            clean[name] = number
        # only what differs is kept: the rest goes on following the lists
        now = prices_for(model, self._prices()) or {}
        clean = {name: value for name, value in clean.items() if now.get(name) != value}
        prices = dict(self.config.model_prices)
        prices[model] = prices.get(model, {}) | clean
        self.config.model_prices = prices
        update_config(self.config_path, model_prices=prices)
        self._hand_out_prices()

    async def set_cache(self, model: str, mode: str) -> int:
        """Sets the cache of every block with this model, in every scheme. How many changed."""
        if mode not in CACHE_MODES:
            raise ValueError(f"unknown cache mode: {mode}")
        changed = 0
        for bot in self.config.bots:
            for block in bot.blocks:
                if block.model == model and block.cache != mode:
                    block.cache = mode
                    changed += 1
        if changed:
            self._save_bots()
            self.emit("bots")
        return changed

    async def unblock(self, author_id: str) -> None:
        self.state.unblock(author_id)
        self.state.commit()

    # --- chats ---

    async def chats(self, bot_id: str) -> list[dict]:
        """The account's groups and channels, with this scheme's choice; topics for forums."""
        bot = self._bot(bot_id)
        if self.live and self.live.chats:
            return await self._describe_chats(bot, await self.live.all_chats(), self.live.source)
        session = self.secrets.get(KEYRING_SESSION)
        if not session:
            raise UserError(tr("Сначала войдите в Telegram."))
        if self.status == "login_lost":
            raise UserError(tr("Вход в Telegram слетел. Войдите заново."))
        if self.status == "connecting":
            raise UserError(tr("Подключаюсь к Telegram, подождите немного."))
        client = self.client_factory(self.config, session)
        try:
            await asyncio.wait_for(client.connect(), 30)
            source = self.source_factory(client)
            if not await source.logged_in():
                raise UserError(tr("Вход в Telegram слетел. Войдите заново."))
            return await self._describe_chats(bot, await source.chats(), source)
        except (asyncio.TimeoutError, ConnectionError, OSError) as e:
            raise UserError(tr("Нет связи с Telegram. Проверьте интернет.")) from e
        finally:
            await client.disconnect()

    async def _describe_chats(self, bot: BotConfig, found: list, source) -> list[dict]:
        result = []
        for c in found:
            item = {"id": c.id, "title": c.title, "channel": c.type.endswith("channel"),
                    "on": c.id in bot.chats, "topics": []}
            if getattr(c, "forum", False) and hasattr(source, "topics"):
                picked = set(bot.topics.get(str(c.id), []))
                try:
                    item["topics"] = [{"id": t, "title": name, "on": t in picked}
                                      for t, name in await source.topics(c)]
                except Exception:  # topics are a nicety: the chat itself still works
                    log.exception("topics were not read")
            result.append(item)
        return result

    async def set_topics(self, bot_id: str, chat_id: int, topics: list[int]) -> None:
        """Which topics of a group the scheme reads; an empty list means all of them."""
        bot = self._bot(bot_id)
        if topics:
            bot.topics[str(chat_id)] = sorted(set(int(t) for t in topics))
        else:
            bot.topics.pop(str(chat_id), None)
        self._save_bots()
        self.emit("bots")

    async def set_chat(self, bot_id: str, chat_id: int, on: bool) -> None:
        bot = self._bot(bot_id)
        was_runnable = self._runnable(bot)
        bot.chats = [c for c in bot.chats if c != chat_id] + ([chat_id] if on else [])
        self._save_bots()
        self.emit("bots")
        still_wanted = any(chat_id in b.chats for b in self.config.bots if self._runnable(b))
        if not on and not still_wanted:
            self.state.forget_chat(_bare(chat_id))
            self.state.commit()
        if self._runnable(bot) != was_runnable:
            await self._restart_reading()  # a bot starts or stops
        elif self.live and self.live.chats and self.live.wanted():
            await self.live.change_chats()

    # --- first-run steps ---

    async def set_api(self, api_id: str, api_hash: str) -> None:
        try:
            number, text = check_api(api_id, api_hash)
        except ValueError as e:
            raise UserError(str(e)) from e
        self.config.api_id, self.config.api_hash = number, text.lower()
        update_config(self.config_path, api_id=number, api_hash=text.lower())

    async def start_login(self) -> None:
        """Emits "qr" (url), "password" (was the last one wrong), "login_done", "login_failed"."""
        await self.cancel_setup()
        self._setup = asyncio.create_task(self._login())

    async def _login(self) -> None:
        async def ask_password(wrong: bool) -> str:
            self._password = asyncio.get_running_loop().create_future()
            self.emit("password", wrong)
            return await self._password

        client = None
        try:
            client = self.client_factory(self.config, "")
            await asyncio.wait_for(client.connect(), 30)
            await qr_login(client, lambda url: self.emit("qr", url), ask_password)
            self.secrets.set(KEYRING_SESSION, client.session.save())
        except asyncio.CancelledError:
            raise
        except ValueError as e:
            self.emit("login_failed", str(e))
            return
        except (asyncio.TimeoutError, ConnectionError, OSError):
            self.emit("login_failed", tr("Нет связи с Telegram. Проверьте интернет."))
            return
        except Exception:
            log.exception("login failed")
            self.emit("login_failed", tr("Не получилось войти. Попробуйте ещё раз."))
            return
        finally:
            if client:
                await client.disconnect()
        await self._restart_reading()
        self.emit("login_done")

    async def send_password(self, password: str) -> None:
        if self._password and not self._password.done():
            self._password.set_result(password)

    async def check_bot(self, bot_id: str, token: str | None) -> str:
        """Checks a token (None: the bot's saved one) and starts waiting for a message.

        The token is saved with the chosen chat, so an unfinished change breaks nothing.
        Returns the Telegram bot's name. Emits "bot_chat" ((chat id, name)) for every chat
        that writes.
        """
        target = self._bot(bot_id)
        await self.cancel_setup()
        bot = None
        token = token.strip() if token else self.secrets.get(target.token_key)
        try:
            bot = self.bot_factory(token or "")
            username = await bot_username(bot)
        except (ValueError, BotError) as e:
            if bot:
                await bot.close()
            raise UserError(tr("Этот токен не подходит. Скопируйте его целиком "
                               "из чата с BotFather.")) from e
        except BotUnavailable as e:
            await bot.close()
            raise UserError(tr("Нет связи с Telegram. Проверьте интернет.")) from e
        self._new_token, self._setup_bot_id, self._new_username = token, bot_id, username
        self._chat_titles = {}
        for task in self._buttons:  # only one can receive the bot's messages
            task.cancel()
        self._buttons = []
        self._bot_setup = bot
        self._setup = asyncio.create_task(self._wait_for_writers(bot))
        return username

    async def _wait_for_writers(self, bot: Bot) -> None:
        while True:
            try:
                async for chat_id, name, thread, topic in writers(bot):
                    self._chat_titles[(chat_id, thread)] = (name, topic)
                    self.emit("bot_chat", (chat_id, name, thread, topic))
            except (BotUnavailable, BotError) as e:
                log.warning("waiting for a bot message: %s", e)
                await asyncio.sleep(5)

    async def choose_bot_chat(self, chat_id: int, thread_id: int | None = None) -> None:
        """thread_id: the topic, when the bot was written to inside a group with topics."""
        if not self._bot_setup:
            raise UserError(tr("Подключите бота заново."))
        target = self._bot(self._setup_bot_id)
        try:
            await greet(self._bot_setup, chat_id, thread_id)
        except (BotError, BotUnavailable) as e:
            raise UserError(tr("Бот не смог написать в этот чат. Попробуйте ещё раз.")) from e
        was_runnable = self._runnable(target)
        self.secrets.set(target.token_key, self._new_token)
        target.bot_chat_id = chat_id
        target.bot_username = self._new_username
        target.bot_chat_title, target.bot_topic_title = self._chat_titles.get(
            (chat_id, thread_id), ("", ""))
        target.bot_thread_id = thread_id
        self._save_bots()
        old = self.outboxes[target.id].bot
        self.outboxes[target.id].bot = None
        self._connect_outbox(target)
        self._refresh_own_bots()
        self._set_problem(f"bot:{target.id}", None)
        await self.cancel_setup()
        if self._runnable(target) != was_runnable:
            await self._restart_reading()
        self.emit("bots")
        if old and all(o.bot is not old for o in self.outboxes.values()):
            await asyncio.sleep(0)
            await old.close()

    async def cancel_setup(self) -> None:
        """Stops a login or a bot connection that was not finished."""
        await _cancel(self._setup)
        self._setup = None
        if self._bot_setup:
            await self._bot_setup.close()
            self._bot_setup = None
        if not any(not t.done() for t in self._buttons):
            self._restart_buttons()

    # --- the companies, their keys and models ---

    async def companies(self) -> list[dict]:
        """All the companies, whether there is a key and which schemes need it."""
        keys = self._keys()
        return [{"id": c.id, "name": c.name, "note": tr(c.note), "site": c.site,
                 "has_key": c.id in keys, "used": self._users_of(c.id)}
                for c in COMPANIES.values()]

    def _users_of(self, company: str) -> list[str]:
        return [bot.name for bot in self.config.bots
                if any(company_of(b.model).id == company for b in bot.blocks)]

    async def set_key(self, key: str, company: str = "anthropic") -> None:
        """Checks the key with a free request for the list of models, then saves it."""
        key, about = key.strip(), COMPANIES[company]
        try:
            found = await self._ask_models(company, key)
        except AIConfigError as e:
            if e.code == NO_COUNTRY:
                raise UserError(tr("{} не работает в вашей стране.", about.name)) from None
            if e.code != NO_MONEY:
                raise UserError(tr("Этот ключ не подходит. Скопируйте его целиком.")) from None
            found = []  # the key is right, only the account is empty
        except (AIUnavailable, ValueError):
            raise UserError(tr("Не получилось проверить ключ. Проверьте интернет.")) from None
        self.catalog.put(company, found)
        self.secrets.set(about.secret, key)
        self._set_problem("ai", None)
        await self._restart_reading()
        self.emit("bots")

    async def delete_key(self, company: str) -> None:
        if users := self._users_of(company):
            raise UserError(tr("Этот ключ нужен схемам: {}. Сначала выберите в их блоках модели "
                               "другой компании.", ", ".join(f"«{name}»" for name in users)))
        self._drop_secret(COMPANIES[company].secret)
        await self._restart_reading()
        self.emit("bots")

    async def _ask_models(self, company: str, key: str) -> list[Found]:
        """The company's own list of models. AIConfigError: the key is wrong."""
        ai = self.ai_factory({company: key})
        try:
            if company != "anthropic":
                return await ai.others[company].models()
            page = await ai.client.models.list(limit=100)
            return [Found(m.id) for m in getattr(page, "data", None) or ()
                    if suits(company, m.id)]
        except anthropic.AuthenticationError as e:
            raise AIConfigError("wrong key", NO_KEY) from e
        except (anthropic.APIConnectionError, anthropic.APIStatusError) as e:
            raise AIUnavailable("no list of models") from e
        finally:
            await ai.close()

    async def models(self) -> list[dict]:
        """What a block may be given, company by company, the cheaper ones first."""
        prices, keys, result = self._prices(), self._keys(), []
        used = {b.model for bot in self.config.bots for b in bot.blocks}
        for c in COMPANIES.values():
            names = set(self.catalog.models(c.id)) | {m for m in used if company_of(m).id == c.id}
            rows = [{"id": model, "name": model_name(model), "company": c.id,
                     "company_name": c.name, "has_key": c.id in keys,
                     "prices": prices_for(model, prices)} for model in names]
            result += sorted(rows, key=lambda r: (
                r["prices"] is None, (r["prices"] or {}).get("output", 0), r["name"]))
        return result

    async def refresh_models(self, force: bool = False) -> str:
        """Asks the companies for their current lists. Returns whom it did not reach.

        OpenRouter's list is open to everybody: the prices of the other companies come from it.
        """
        keys = self._keys()
        wanted = [c for c in COMPANIES if (c in keys or c == "openrouter")
                  and (force or self.catalog.stale(c))]
        answers = await asyncio.gather(*(self._ask_models(c, keys.get(c, "")) for c in wanted),
                                       return_exceptions=True)
        failed = []
        for company, found in zip(wanted, answers):
            if isinstance(found, BaseException):
                log.warning("the list of %s models: %s", company, type(found).__name__)
                failed.append(COMPANIES[company].name)
            else:
                self.catalog.put(company, found)
        self._hand_out_prices()
        return ", ".join(failed)

    async def try_block(self, blocks: list[dict], index: int) -> dict:
        """One real, paid request: the block's model answers about the made-up message."""
        loaded = [Block.load(raw) for raw in blocks]
        block = _valid_block(loaded[index], index + 1)
        values, started = sample_values(loaded, index), time.monotonic()
        ai = self.ai_factory(self._keys())
        prices = self._prices()
        call, answer, error = None, None, ""
        try:
            answer = await ai.ask(block, render_prompt(block.prompt, values))
            call = answer.call
        except AIBadAnswer as e:
            call, error = e.call, tr("Модель ответила не по форме. Возьмите другую или сделайте "
                                     "задание проще.")
        except AIConfigError as e:
            raise UserError(tr(*explain_ai(e))) from None
        except AIUnavailable:
            raise UserError(tr("Модель сейчас не отвечает. Попробуйте чуть позже.")) from None
        finally:
            await ai.close()
        cost = call.cost(prices) if call else None
        if call:
            self.state.add_call(int(time.time()), "", None, index + 1, call, cost, False, "bad")
            self.state.commit()
        ok, why = passes(block, answer) if answer else (False, "")
        return {"text": answer.text if answer else "", "error": error, "cost": cost,
                "refused": bool(answer and answer.refused), "passed": ok, "why": why,
                "seconds": time.monotonic() - started}

    def _drop_secret(self, name: str) -> None:
        if hasattr(self.secrets, "delete"):
            self.secrets.delete(name)
        else:
            self.secrets.pop(name, None)


async def _cancel(task: asyncio.Task | None) -> None:
    if task and not task.done():
        task.cancel()
        await asyncio.wait([task])


def _entry(row) -> dict:
    sent = row["reason"] == "sent" or bool(row["corrected"])
    title = row["detail"] if row["reason"] == "sent" else ""
    return {
        "id": row["id"], "date": row["date"], "chat": row["chat_title"] or "",
        "author": row["author_name"] or "", "text": row["text"] or "", "sent": sent,
        "title": title or " ".join((row["text"] or "").split())[:60],
        "reason": tr("Вы отметили: это был заказ") if row["corrected"]
        else tr("Игнорирую из-за слова «{}»", row['detail']) if row["reason"] == "stop_word"
        else tr("Отсеял {}", row['detail']) if row["reason"] == "ai_dropped" and row["detail"]
        else tr(REASONS.get(row["reason"], row["reason"])),
        "can_correct": not sent and bool(row["payload"])
        and row["reason"] not in ("service", "no_text"),
    }


def _valid_block(block: Block, number: int) -> Block:
    """Refuses a chain that could not work, with the reason in plain words."""
    where = tr("Блок {}", number)
    if not known(block.model):
        raise UserError(tr("{}: выберите модель.", where))
    if not block.prompt.strip():
        raise UserError(tr("{}: напишите задание для нейросети.", where))
    if block.cache not in CACHE_MODES:
        block.cache = "auto"
    block.name = " ".join(block.name.split())[:60] or tr("Блок {}", number)
    names = set()
    for f in block.fields:
        f.name = " ".join(f.name.split()).lower()[:40]
        if not f.name:
            raise UserError(tr("{}: у каждого поля ответа должно быть название.", where))
        if f.name in names:
            raise UserError(tr("{}: поле «{}» встречается дважды.", where, f.name))
        if f.kind not in KINDS:
            raise UserError(tr("{}: у поля «{}» не выбран вид.", where, f.name))
        f.options = [o.strip() for o in f.options if o.strip()]
        if f.kind == "choice" and len(f.options) < 2:
            raise UserError(tr("{}: у поля «{}» перечислите хотя бы два варианта.", where, f.name))
        names.add(f.name)
    kinds = {f.name: f.kind for f in block.fields}
    for c in block.conditions:
        c.field = " ".join(c.field.split()).lower()
        if c.field not in kinds or c.op not in OPERATORS[kinds[c.field]]:
            raise UserError(tr("{}: условие про «{}» не подходит к полям ответа.", where, c.field))
        if c.op in ("ge", "le"):
            try:
                float(c.value.replace(",", "."))
            except ValueError:
                raise UserError(tr("{}: в условии про «{}» нужно число.", where, c.field)) from None
        if c.op in ("in", "has") and not c.value.strip():
            raise UserError(tr("{}: в условии про «{}» напишите, что искать.", where, c.field))
    return block
