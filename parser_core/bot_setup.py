"""Connecting the bot: check the token and find out which chat the cards go to."""
from collections.abc import AsyncIterator

from .bot import Bot, BotError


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
