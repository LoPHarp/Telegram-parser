"""Everything the window needs: runs the core and answers simple questions.

All methods run in the core's event loop. `emit(kind, data)` tells the window what happened.
"""
import asyncio
import datetime
import logging
import time
from pathlib import Path

import anthropic
from telethon.errors import AuthKeyError, UnauthorizedError

from .account import check_api, qr_login
from .ai import AI, AIConfigError
from .bot import Bot, BotError, BotUnavailable
from .bot_setup import bot_username, greet, writers
from .buttons import Buttons
from .config import (
    KEYRING_API_KEY,
    KEYRING_BOT_TOKEN,
    KEYRING_SESSION,
    Secrets,
    load_config,
    update_config,
)
from .delivery import Outbox
from .export import export
from .live import Live, LoginLost, NoChats, _bare
from .models import Group
from .pipeline import REASONS, Pipeline
from .state import State
from .telegram import TelegramSource, make_client

log = logging.getLogger(__name__)
CONNECT_PATIENCE = 10  # seconds before "connecting" becomes "no connection"
RETRY_PAUSE = 15
EXPORT_PAUSE = 300


NO_CREW_NOTE = ("Опишите в настройках, какие заказы вам нужны. "
                "Пока присылаются все, где кто-то ищет исполнителя.")


class UserError(Exception):
    """The text is shown to the user as is."""


def make_ai(config, key: str) -> AI:
    return AI(config, anthropic.AsyncAnthropic(api_key=key))


def explain_ai(error: AIConfigError) -> str:
    text = str(error).lower()
    if "credit" in text or "billing" in text or error.code == 402:
        return "На счёте Anthropic закончились деньги. Заказы подождут пополнения."
    if error.code in (401, 403):
        return "Ключ Anthropic не подходит. Проверьте его в настройках."
    return "Anthropic не принимает запросы. Заказы подождут, программа повторит сама."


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
        self.source_factory = source_factory
        self.status = "connecting"  # connecting, working, paused, offline, login_lost, setup
        self.problems: dict[str, str] = {}
        self.last_message: int | None = None
        self.paused = False
        self.account_name = ""
        self.live: Live | None = None
        self.outbox: Outbox | None = None  # one for the whole life of the engine
        self.state: State | None = None
        self._wake = asyncio.Event()
        self._reader: asyncio.Task | None = None
        self._buttons: asyncio.Task | None = None
        self._setup: asyncio.Task | None = None  # QR login or bot connection in progress
        self._password: asyncio.Future | None = None
        self._bot_setup: Bot | None = None
        self._new_token = ""
        self._quitting = False
        self.export_folder = db_path.parent / "journal"
        self._exporter: asyncio.Task | None = None
        self._export_lock = asyncio.Lock()
        self._changed_since_export = True

    # --- life cycle ---

    async def open(self) -> None:
        self.state = State(self.db_path, keep_payload=True)
        self.outbox = Outbox(None, self.state, 0, self.config.max_photos)
        self._connect_outbox()
        self._restart_buttons()
        self._reader = asyncio.create_task(self._read_forever())
        self._exporter = asyncio.create_task(self._export_forever())

    async def close(self) -> None:
        self._quitting = True
        if self.live:
            self.live.stopping = True  # let the message in work finish
            await asyncio.wait([self._reader], timeout=4)
        for task in (self._setup, self._reader, self._buttons, self._exporter):
            await _cancel(task)
        await self._export()
        for bot in (self._bot_setup, self.outbox.bot):
            if bot:
                await bot.close()
        self.state.close()

    def _set_status(self, status: str) -> None:
        if status != self.status:
            self.status = status
            self.emit("status")

    def _set_problem(self, name: str, text: str | None) -> None:
        if self.problems.get(name) == text:
            return
        self.problems.pop(name, None)
        if text:
            self.problems[name] = text
        self.emit("status")

    # --- reading ---

    async def _read_forever(self) -> None:
        while not self._quitting:
            self._wake.clear()
            wait: float | None = None  # seconds before the next try; None = until woken
            if not self._ready():
                self._set_status("setup")
            elif self.paused:
                self._set_status("paused")
            else:
                try:
                    await self._read_once()
                    wait = 0
                except (LoginLost, UnauthorizedError, AuthKeyError):
                    self._set_status("login_lost")
                except NoChats:
                    self._set_problem("chats", "Выбранных чатов больше нет в аккаунте. "
                                               "Выберите другие.")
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

    def _ready(self) -> bool:
        return bool(self.config.api_id and self.config.api_hash and self.config.chats
                    and self.config.bot_chat_id is not None
                    and all(self.secrets.get(name) for name in
                            (KEYRING_SESSION, KEYRING_BOT_TOKEN, KEYRING_API_KEY)))

    async def _read_once(self) -> None:
        self._set_status("connecting")
        client = self.client_factory(self.config, self.secrets.get(KEYRING_SESSION))
        ai = self.ai_factory(self.config, self.secrets.get(KEYRING_API_KEY))
        ai.on_cost = self._spent
        try:
            await self._connect(client)
            source = self.source_factory(client)
            if not await source.logged_in():
                raise LoginLost("login lost")
            self.account_name = await source.account_name()
            self.live = Live(self.config, self.state, source,
                             Pipeline(self.config, self.state, ai), self.outbox,
                             say=lambda text: None, on_event=self._on_live_event)
            await self.live.run()
        finally:
            self.live = None
            await client.disconnect()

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
            if not self.paused:
                self._set_status("working")
        elif kind == "offline":
            if not self.paused:
                self._set_status("offline")
        elif kind == "message":
            self.last_message = max(self.last_message or 0, data)
            self.emit("message")
        elif kind == "decision":
            if data == "pending_ai" and "ai" not in self.problems:
                self._set_problem("ai", "Проверка сообщений временно недоступна. "
                                        "Программа повторит сама.")
            self._journal_changed()
        elif kind == "ok":
            self._set_problem(data, None)
        elif kind == "problem":
            name, error = data
            self._set_problem(name, explain_ai(error) if name == "ai" else
                              "Бот не смог прислать заказ. Проверьте, куда слать, в настройках.")

    def _spent(self, stage: str, dollars: float) -> None:
        self.state.add_usage(datetime.date.today().isoformat(), stage, dollars)

    async def _restart_reading(self) -> None:
        """Lets the message in work finish; the loop then starts again with new settings."""
        if self.live:
            self.live.stopping = True
        else:
            self._reader.cancel()
            await asyncio.wait([self._reader])
            self._reader = asyncio.create_task(self._read_forever())
        self._wake.set()

    async def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self._set_status("paused")
            await self._restart_reading()
        else:
            self._wake.set()

    # --- buttons under the cards ---

    def _bot_ready(self) -> bool:
        return bool(self.secrets.get(KEYRING_BOT_TOKEN)) and self.config.bot_chat_id is not None

    def _connect_outbox(self) -> None:
        if self._bot_ready():
            self.outbox.bot = self.bot_factory(self.secrets.get(KEYRING_BOT_TOKEN))
            self.outbox.chat_id = self.config.bot_chat_id

    def _restart_buttons(self) -> None:
        self._buttons = asyncio.create_task(self._buttons_forever())

    async def _buttons_forever(self) -> None:
        if not self._bot_ready():
            return
        buttons = Buttons(self.outbox.bot, self.state, self.config.bot_chat_id, self.outbox,
                          on_mark=lambda card, kind: self._journal_changed(),
                          on_poll=lambda: self._set_problem("bot", None))
        while True:
            try:
                await buttons.listen()
            except BotError as e:
                if e.code == 409:
                    text = "Этим ботом пользуется другая запущенная программа."
                else:
                    text = "Бот не работает. Проверьте его в настройках."
                self._set_problem("bot", text)
            except Exception:
                log.exception("buttons stopped, will be restarted")
            await asyncio.sleep(RETRY_PAUSE)

    # --- what the window shows ---

    async def home(self) -> dict:
        midnight = datetime.datetime.combine(datetime.date.today(), datetime.time())
        return {
            "status": self.status,
            "problem": next(iter(self.problems.values()), "") or (
                "" if self.config.crew_description.strip() else NO_CREW_NOTE),
            "last_message": self.last_message,
            "counts": self.state.counts(int(midnight.timestamp())),
            "orders": [_entry(row) for row in self.state.entries("orders", limit=3)],
        }

    async def journal(self, kind: str = "all", before: int | None = None) -> list[dict]:
        return [_entry(row) for row in self.state.entries(kind, before)]

    async def was_order(self, journal_id: int) -> bool:
        """Sends the card and remembers the example. False if it will be sent later."""
        row = self.state.entry(journal_id)
        if not row or row["corrected"] or not row["payload"]:
            raise UserError("Это сообщение слишком старое, карточку уже не сделать.")
        if not self._bot_ready():
            raise UserError("Сначала подключите бота в настройках.")
        group = Group.unpack(row["payload"])
        title = " ".join(group.text.split())
        title = title[:57] + "…" if len(title) > 58 else title
        self.state.correct(journal_id)
        try:
            sent = await self.outbox.deliver(group, title, mark="yes")
        except BotError as e:
            raise UserError("Бот не смог прислать заказ. Проверьте, куда слать.") from e
        self._journal_changed()
        return sent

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
            try:
                await asyncio.to_thread(export, self.db_path, self.export_folder)
                return True
            except Exception:  # for example, a file is open in another program
                log.exception("journal files were not written")
                self._changed_since_export = True
                return False

    async def export_now(self) -> str:
        """Brings the files up to date; returns their folder."""
        if not await self._export():
            raise UserError("Не получилось сохранить файлы. Если какой-то из них открыт, "
                            "закройте его.")
        return str(self.export_folder)

    async def setup_state(self) -> dict:
        """What is already configured: the first-run wizard skips the finished steps."""
        return {
            "api": bool(self.config.api_id and self.config.api_hash),
            "login": bool(self.secrets.get(KEYRING_SESSION)),
            "chats": bool(self.config.chats),
            "bot": self._bot_ready(),
            "key": bool(self.secrets.get(KEYRING_API_KEY)),
        }

    async def settings(self) -> dict:
        c = self.config
        spent = self.state.spending(datetime.date.today().strftime("%Y-%m"))
        return {
            "catch_up": c.catch_up, "catch_up_hours": c.catch_up_hours,
            "crew_description": c.crew_description, "keep_awake": c.keep_awake,
            "keywords_enabled": c.keywords_enabled, "keywords": list(c.keywords),
            "stop_words": list(c.stop_words),
            "blacklist": [(r["author_id"], r["author_name"] or "Без имени")
                          for r in self.state.blocked()],
            "account": self.account_name, "spent": spent,
            "has_key": bool(self.secrets.get(KEYRING_API_KEY)),
            "has_bot": self._bot_ready(),
        }

    async def update(self, values: dict) -> None:
        """Saves settings; they work from the next message on."""
        update_config(self.config_path, **values)
        for name, value in values.items():
            setattr(self.config, name, value)
        if self.live and {"keywords", "stop_words"} & set(values):
            self.live.pipeline.filters.reload()

    async def unblock(self, author_id: str) -> None:
        self.state.unblock(author_id)
        self.state.commit()

    # --- chats ---

    async def chats(self) -> list[dict]:
        if self.live and self.live.chats:
            found = await self.live.all_chats()
        else:
            session = self.secrets.get(KEYRING_SESSION)
            if not session:
                raise UserError("Сначала войдите в Telegram.")
            if self.status == "login_lost":
                raise UserError("Вход в Telegram слетел. Войдите заново.")
            if not self.paused and self._ready():
                raise UserError("Подключаюсь к Telegram, подождите немного.")
            client = self.client_factory(self.config, session)
            try:
                await asyncio.wait_for(client.connect(), 30)
                source = self.source_factory(client)
                if not await source.logged_in():
                    raise UserError("Вход в Telegram слетел. Войдите заново.")
                found = await source.chats()
            except (asyncio.TimeoutError, ConnectionError, OSError) as e:
                raise UserError("Нет связи с Telegram. Проверьте интернет.") from e
            finally:
                await client.disconnect()
        chosen = set(self.config.chats)
        return [{"id": c.id, "title": c.title, "channel": c.type.endswith("channel"),
                 "on": c.id in chosen} for c in found]

    async def set_chat(self, chat_id: int, on: bool) -> None:
        chats = [c for c in self.config.chats if c != chat_id] + ([chat_id] if on else [])
        await self.update({"chats": chats})
        if self.live and self.live.chats and chats:
            await self.live.change_chats()
            return
        if not on:
            self.state.forget_chat(_bare(chat_id))
            self.state.commit()
        if self.live:  # nothing left to listen to, or it is still starting
            self.live.stopping = True
        self._wake.set()

    # --- first-run steps ---

    async def set_api(self, api_id: str, api_hash: str) -> None:
        try:
            number, text = check_api(api_id, api_hash)
        except ValueError as e:
            raise UserError(str(e)) from e
        await self.update({"api_id": number, "api_hash": text.lower()})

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
            self.emit("login_failed", "Нет связи с Telegram. Проверьте интернет.")
            return
        except Exception:
            log.exception("login failed")
            self.emit("login_failed", "Не получилось войти. Попробуйте ещё раз.")
            return
        finally:
            if client:
                await client.disconnect()
        await self._restart_reading()
        self.emit("login_done")

    async def send_password(self, password: str) -> None:
        if self._password and not self._password.done():
            self._password.set_result(password)

    async def check_bot(self, token: str | None) -> str:
        """Checks a token (None: the saved one) and starts waiting for a message.

        The token is saved with the chosen chat, so an unfinished change breaks nothing.
        Returns the bot's name. Emits "bot_chat" ((chat id, name)) for every chat that writes.
        """
        await self.cancel_setup()
        bot = None
        token = token.strip() if token else self.secrets.get(KEYRING_BOT_TOKEN)
        try:
            bot = self.bot_factory(token or "")
            username = await bot_username(bot)
        except (ValueError, BotError) as e:
            if bot:
                await bot.close()
            raise UserError("Этот токен не подходит. Скопируйте его целиком "
                            "из чата с BotFather.") from e
        except BotUnavailable as e:
            await bot.close()
            raise UserError("Нет связи с Telegram. Проверьте интернет.") from e
        self._new_token = token
        await _cancel(self._buttons)  # only one can receive the bot's messages
        self._bot_setup = bot
        self._setup = asyncio.create_task(self._wait_for_writers(bot))
        return username

    async def _wait_for_writers(self, bot: Bot) -> None:
        while True:
            try:
                async for found in writers(bot):
                    self.emit("bot_chat", found)
            except (BotUnavailable, BotError) as e:
                log.warning("waiting for a bot message: %s", e)
                await asyncio.sleep(5)

    async def choose_bot_chat(self, chat_id: int) -> None:
        if not self._bot_setup:
            raise UserError("Подключите бота заново.")
        try:
            await greet(self._bot_setup, chat_id)
        except (BotError, BotUnavailable) as e:
            raise UserError("Бот не смог написать в этот чат. Попробуйте ещё раз.") from e
        self.secrets.set(KEYRING_BOT_TOKEN, self._new_token)
        await self.update({"bot_chat_id": chat_id})
        old = self.outbox.bot
        self._connect_outbox()
        self._set_problem("bot", None)
        await self.cancel_setup()
        self._wake.set()
        if old:
            await asyncio.sleep(0)
            await old.close()

    async def cancel_setup(self) -> None:
        """Stops a login or a bot connection that was not finished."""
        await _cancel(self._setup)
        self._setup = None
        if self._bot_setup:
            await self._bot_setup.close()
            self._bot_setup = None
        if self._buttons is None or self._buttons.done():
            self._restart_buttons()

    async def set_key(self, key: str) -> None:
        """Checks the key with a free request, then saves it."""
        key = key.strip()
        client = self.ai_factory(self.config, key).client
        try:
            await client.models.list(limit=1)
        except anthropic.AuthenticationError as e:
            raise UserError("Этот ключ не подходит. Скопируйте его целиком.") from e
        except (anthropic.APIConnectionError, anthropic.APIStatusError, ValueError) as e:
            raise UserError("Не получилось проверить ключ. Проверьте интернет.") from e
        self.secrets.set(KEYRING_API_KEY, key)
        self._set_problem("ai", None)
        await self._restart_reading()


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
        "reason": "Вы отметили: это был заказ" if row["corrected"]
        else f"Игнорирую из-за слова «{row['detail']}»" if row["reason"] == "stop_word"
        else REASONS.get(row["reason"], row["reason"]),
        "can_correct": not sent and bool(row["payload"])
        and row["reason"] not in ("service", "no_text"),
    }
