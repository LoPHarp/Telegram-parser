"""Terminal setup of the reading account: api_id and api_hash, QR login, chats to listen."""
import asyncio
import getpass
import re
import socket
from contextlib import contextmanager
from pathlib import Path

import qrcode
from telethon.errors import (
    ApiIdInvalidError,
    PasswordHashInvalidError,
    SessionPasswordNeededError,
)

from .config import Config, get_session, set_session, update_config
from .telegram import TelegramSource, make_client

LOCK_PORT = 47631
KINDS = {"channel": "канал", "supergroup": "группа", "group": "обычная группа"}


@contextmanager
def single_instance():
    """The same session used twice at once can get it revoked by Telegram."""
    with socket.socket() as lock:
        try:
            lock.bind(("127.0.0.1", LOCK_PORT))
        except OSError:
            raise ValueError("Программа уже запущена в другом окне. Сначала остановите её.") from None
        yield


def set_api(config_path: Path) -> None:
    api_id = getpass.getpass("api_id (число с my.telegram.org, ввод не виден): ").strip()
    api_hash = getpass.getpass("api_hash (ввод не виден): ").strip()
    if not api_id.isdigit():
        raise ValueError("api_id должен быть числом")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
        raise ValueError("api_hash должен состоять из 32 букв и цифр, проверьте копирование")
    update_config(config_path, api_id=int(api_id), api_hash=api_hash)
    print("Сохранено. Теперь вход: python -m parser_core login")


def qr_text(url: str) -> str:
    """QR in black on white whatever the terminal theme is."""
    code = qrcode.QRCode(border=2)
    code.add_data(url)
    matrix = code.get_matrix()
    if len(matrix) % 2:
        matrix.append([False] * len(matrix[0]))
    blocks = {(True, True): "█", (True, False): "▀", (False, True): "▄", (False, False): " "}
    return "\n".join(
        "\033[30;107m" + "".join(blocks[pair] for pair in zip(top, bottom)) + "\033[0m"
        for top, bottom in zip(matrix[::2], matrix[1::2]))


async def login(config: Config) -> None:
    saved = get_session()
    client = make_client(config, saved or "")
    await client.connect()
    try:
        if saved and await client.is_user_authorized():
            print("Вы уже вошли. Дальше: python -m parser_core chats")
            return
        try:
            qr = await client.qr_login()
        except ApiIdInvalidError:
            raise ValueError("Telegram не принял api_id и api_hash. "
                             "Выполните set-api ещё раз.") from None
        while True:
            print("\nВ телефоне: Настройки → Устройства → Подключить устройство, "
                  "и наведите камеру на код.\n")
            print(qr_text(qr.url), flush=True)
            try:
                await qr.wait()
                break
            except asyncio.TimeoutError:
                await qr.recreate()
                print("\nКод устарел, вот новый.")
            except SessionPasswordNeededError:
                await _enter_password(client)
                break
        set_session(client.session.save())
        print("Вход выполнен. Дальше: python -m parser_core chats")
    finally:
        await client.disconnect()


async def _enter_password(client) -> None:
    while True:
        password = getpass.getpass("Облачный пароль Telegram (2FA, ввод не виден): ")
        try:
            await client.sign_in(password=password)
            return
        except PasswordHashInvalidError:
            print("Пароль не подошёл, попробуйте ещё раз.")


def parse_choice(answer: str, count: int) -> list[int]:
    numbers = [int(n) for n in re.findall(r"\d+", answer)]
    if wrong := [n for n in numbers if not 1 <= n <= count]:
        raise ValueError(f"Нет чата с номером {wrong[0]}")
    return sorted(set(numbers))


async def choose_chats(config: Config, config_path: Path) -> None:
    session = get_session()
    if not session:
        raise ValueError("Сначала войдите: python -m parser_core login")
    client = make_client(config, session)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise ValueError("Вход слетел. Выполните: python -m parser_core login")
        chats = await TelegramSource(client).chats()
    finally:
        await client.disconnect()
    print("\nГруппы и каналы аккаунта (отмеченные уже слушаются):")
    for number, chat in enumerate(chats, 1):
        mark = "x" if chat.id in config.chats else " "
        print(f"{number:4}. [{mark}] {chat.title} ({KINDS[chat.type.split('_')[1]]})")
    while True:
        answer = input("\nНомера чатов, которые слушать, через пробел "
                       "(Enter: оставить как есть): ")
        if not answer.strip():
            return
        try:
            numbers = parse_choice(answer, len(chats))
        except ValueError as e:
            print(e)
            continue
        update_config(config_path, chats=[chats[n - 1].id for n in numbers])
        print("Будут слушаться:", ", ".join(chats[n - 1].title for n in numbers))
        print("Запуск: python -m parser_core listen")
        return
