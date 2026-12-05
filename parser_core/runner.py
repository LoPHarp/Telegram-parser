"""Puts the pieces together for `python -m parser_core listen`."""
import asyncio
from pathlib import Path

from telethon.errors import AuthKeyDuplicatedError, UnauthorizedError

from .account import single_instance
from .ai import AI
from .bot import Bot, BotError
from .buttons import Buttons
from .config import Config, get_bot_token, get_session
from .delivery import Outbox
from .live import LOGIN_LOST, Live, LoginLost
from .pipeline import Pipeline
from .state import State
from .telegram import TelegramSource, make_client


async def _buttons_forever(buttons: Buttons, say=print) -> None:
    while True:
        try:
            await buttons.listen()
        except BotError as e:
            say(str(e))
            await asyncio.sleep(30)


async def run_listen(config: Config, ai: AI, db: Path) -> None:
    session, token = get_session(), get_bot_token()
    if not session:
        raise ValueError("Сначала войдите: python -m parser_core login")
    if not token or config.bot_chat_id is None:
        raise ValueError("Бот не подключён. Выполните: python -m parser_core set-bot")
    db.parent.mkdir(parents=True, exist_ok=True)
    with single_instance():
        client = make_client(config, session)
        state, bot = State(db, keep_payload=True), Bot(token)
        tasks = []
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise LoginLost(LOGIN_LOST)
            outbox = Outbox(bot, state, config.bot_chat_id, config.max_photos)
            live = Live(config, state, TelegramSource(client), Pipeline(config, state, ai),
                        outbox, say=lambda text: print(text, flush=True))
            buttons = Buttons(bot, state, config.bot_chat_id, outbox)
            tasks = [asyncio.create_task(live.run()),
                     asyncio.create_task(_buttons_forever(buttons))]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (UnauthorizedError, AuthKeyDuplicatedError):
            raise LoginLost(LOGIN_LOST) from None
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await client.disconnect()
            await bot.close()
            state.close()
