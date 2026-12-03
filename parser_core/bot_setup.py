"""One-time terminal setup: save the bot token and choose where cards go."""
import getpass
from pathlib import Path

from .bot import Bot, BotError
from .config import set_bot_token, update_config


async def connect_bot(config_path: Path) -> None:
    token = getpass.getpass("Токен бота от BotFather (ввод не виден): ").strip()
    bot = Bot(token)
    try:
        try:
            me = await bot.call("getMe")
        except BotError as e:
            raise ValueError("Telegram не принял этот токен. Проверьте, что скопирован целиком.") from e
        set_bot_token(token)
        print(f"Токен сохранён. Бот: @{me['username']}")
        print(f"\nТеперь откройте https://t.me/{me['username']} и нажмите Start "
              "(или напишите боту что угодно).\nЖду сообщение. Отмена: Ctrl+C.")
        offset = 0
        while True:
            for update in await bot.call("getUpdates", {"offset": offset, "timeout": 30,
                                                        "allowed_updates": ["message"]},
                                         timeout=40):
                offset = update["update_id"] + 1
                if not (message := update.get("message")):
                    continue
                chat, author = message["chat"], message.get("from", {})
                name = chat.get("title") or " ".join(
                    filter(None, (author.get("first_name"), author.get("last_name"))))
                reply = input(f"\nНаписали из чата «{name}». Слать карточки сюда? [да/нет] ")
                if reply.strip().lower() not in ("да", "д", "y", "yes"):
                    print("Хорошо, жду другое сообщение.")
                    continue
                update_config(config_path, bot_chat_id=chat["id"])
                await bot.call("getUpdates", {"offset": offset, "timeout": 0})
                await bot.call("sendMessage", {"chat_id": chat["id"],
                                               "text": "Готово. Сюда будут приходить заказы."})
                print("Готово: бот подключён.")
                return
    finally:
        await bot.close()
