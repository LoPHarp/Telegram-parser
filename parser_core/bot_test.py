"""Terminal check of the bot: sends made-up orders and prints button presses."""
import struct
import time
import zlib
from pathlib import Path

from .bot import Bot
from .buttons import Buttons
from .config import Config, get_bot_token
from .delivery import Outbox
from .models import Group, Message
from .state import State


def _png(color: tuple[int, int, int], width: int = 640, height: int = 420) -> bytes:
    """A plain one-colour picture, so the test needs no photo files."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    rows = (b"\x00" + bytes(color) * width) * height
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def _order(msg_id: int, text: str, username: str) -> Group:
    return Group([Message(
        chat_id=1000000000, chat_title="Проверочный чат", chat_type="private_supergroup",
        msg_id=msg_id, date=int(time.time()), author_id="bot-test",
        author_name="Проверочный заказчик", author_username=username, text=text)])


async def run_bot_test(config: Config, db: Path) -> None:
    token = get_bot_token()
    if not token or config.bot_chat_id is None:
        raise ValueError("Бот не подключён. Выполните: python -m parser_core set-bot")
    db.parent.mkdir(parents=True, exist_ok=True)
    state, bot = State(db), Bot(token)
    try:
        username = (await bot.call("getMe"))["username"]
        outbox = Outbox(bot, state, config.bot_chat_id, config.max_photos)
        first = await outbox.deliver(
            _order(1, "Проверка. Нужен мастер положить плитку в ванной.\n"
                      "Лимассол, 5 кв. м, бюджет 1500.", username),
            "Проверка: плитка в ванной", photos=[_png((176, 124, 74)), _png((60, 62, 68))])
        second = await outbox.deliver(
            _order(2, "Проверка. Потек бойлер, нужен кто-то сегодня.", ""),
            "Проверка: потек бойлер", missed=True)
        if not (first and second):
            raise ValueError("Нет связи с Telegram, карточки не отправились.")
        print("Отправил две карточки. Проверьте их в Telegram и нажмите кнопки.\n"
              "Выход: Ctrl+C.", flush=True)
        buttons = Buttons(bot, state, config.bot_chat_id, outbox,
                          on_mark=lambda card, label: print(
                              f"Нажата кнопка «{label}» у карточки {card['id']}", flush=True))
        await buttons.listen()
    finally:
        state.close()
        await bot.close()
