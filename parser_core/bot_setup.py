"""Connecting the bot: check the token and find out which chat the cards go to."""
from collections.abc import AsyncIterator

from .bot import Bot, BotError
from .i18n import tr


async def bot_username(bot: Bot) -> str:
    try:
        return (await bot.call("getMe"))["username"]
    except BotError as e:
        raise ValueError(
            tr("Telegram не принял этот токен. Проверьте, что скопирован целиком.")
        ) from e


async def writers(bot: Bot) -> AsyncIterator[tuple[int, str, int | None, str]]:
    """(chat id, name, topic id, topic name) of every chat that writes to the bot or adds it.

    The topic is there only for a message in a group with topics.
    """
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
            thread = source.get("message_thread_id") if source.get("is_topic_message") else None
            topic = ""
            if thread:
                created = (source.get("reply_to_message") or {}).get("forum_topic_created") or {}
                topic = created.get("name") or tr("тема")
            yield chat["id"], name, thread, topic


async def greet(bot: Bot, chat_id: int, thread_id: int | None = None) -> None:
    params = {"chat_id": chat_id, "text": tr("Готово. Сюда будут приходить заказы.")}
    if thread_id:
        params["message_thread_id"] = thread_id
    await bot.call("sendMessage", params)
