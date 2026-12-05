"""Connecting the bot: check the token and find out which chat the cards go to."""
import getpass
from collections.abc import AsyncIterator
from pathlib import Path

from .bot import Bot, BotError
from .config import set_bot_token, update_config


async def bot_username(bot: Bot) -> str:
    try:
        return (await bot.call("getMe"))["username"]
    except BotError as e:
        raise ValueError("Telegram не принял этот токен. Проверьте, что скопирован целиком.") from e


async def writers(bot: Bot) -> AsyncIterator[tuple[int, str]]:
    """(chat id, name) of every chat that writes to the bot or adds it to a group."""
    offset = 0
    while True:
        updates = await bot.call(
            "getUpdates", {"offset": offset, "timeout": 30,
                           "allowed_updates": ["message", "my_chat_member"]}, timeout=40)
        for update in updates:
            offset = update["update_id"] + 1
            if not (source := update.get("message") or update.get("my_chat_member")):
                continue
            chat, author = source["chat"], source.get("from", {})
            name = chat.get("title") or " ".join(
                filter(None, (author.get("first_name"), author.get("last_name"))))
            yield chat["id"], name


async def greet(bot: Bot, chat_id: int) -> None:
    await bot.call("sendMessage", {"chat_id": chat_id,
                                   "text": "Готово. Сюда будут приходить заказы."})


async def connect_bot(config_path: Path) -> None:
    token = getpass.getpass("Токен бота от BotFather (ввод не виден): ").strip()
    bot = Bot(token)
    try:
        username = await bot_username(bot)
        set_bot_token(token)
        print(f"Токен сохранён. Бот: @{username}")
        print(f"\nТеперь откройте https://t.me/{username} и нажмите Start "
              "(или напишите боту что угодно).\nЖду сообщение. Отмена: Ctrl+C.")
        async for chat_id, name in writers(bot):
            reply = input(f"\nНаписали из чата «{name}». Слать карточки сюда? [да/нет] ")
            if reply.strip().lower() not in ("да", "д", "y", "yes"):
                print("Хорошо, жду другое сообщение.")
                continue
            update_config(config_path, bot_chat_id=chat_id)
            await greet(bot, chat_id)
            print("Готово: бот подключён.")
            return
    finally:
        await bot.close()
