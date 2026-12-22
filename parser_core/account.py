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
from .i18n import tr
from .telegram import make_client

LOCK_PORT = 47631


@contextmanager
def single_instance():
    """The same session used twice at once can get it revoked by Telegram."""
    with socket.socket() as lock:
        try:
            lock.bind(("127.0.0.1", LOCK_PORT))
        except OSError:
            raise ValueError(
                tr("Программа уже запущена в другом окне. Сначала остановите её.")
            ) from None
        yield


def check_api(api_id: str, api_hash: str) -> tuple[int, str]:
    api_id, api_hash = api_id.strip(), api_hash.strip()
    if not api_id.isdigit():
        raise ValueError(tr("api_id должен быть числом"))
    if not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
        raise ValueError(tr("api_hash должен состоять из 32 букв и цифр, проверьте копирование"))
    return int(api_id), api_hash


def set_api(config_path: Path) -> None:
    api_id, api_hash = check_api(
        getpass.getpass("api_id (число с my.telegram.org, ввод не виден): "),
        getpass.getpass("api_hash (ввод не виден): "))
    update_config(config_path, api_id=api_id, api_hash=api_hash)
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


async def qr_login(client, show_qr, ask_password) -> None:
    """show_qr(url) is called for every fresh code; ask_password(wrong) is a coroutine."""
    try:
        qr = await client.qr_login()
    except ApiIdInvalidError:
        raise ValueError(tr("Telegram не принял api_id и api_hash. Введите их ещё раз.")) from None
    while True:
        show_qr(qr.url)
        try:
            await qr.wait()
            return
        except asyncio.TimeoutError:
            await qr.recreate()
        except SessionPasswordNeededError:
            break
    wrong = False
    while True:
        try:
            await client.sign_in(password=await ask_password(wrong))
            return
        except PasswordHashInvalidError:
            wrong = True


async def login(config: Config) -> None:
    def show_qr(url: str) -> None:
        print("\nВ телефоне: Настройки → Устройства → Подключить устройство, "
              "и наведите камеру на код. Код обновляется сам.\n")
        print(qr_text(url), flush=True)

    async def ask_password(wrong: bool) -> str:
        if wrong:
            print("Пароль не подошёл, попробуйте ещё раз.")
        return getpass.getpass("Облачный пароль Telegram (2FA, ввод не виден): ")

    saved = get_session()
    client = make_client(config, saved or "")
    await client.connect()
    try:
        if saved and await client.is_user_authorized():
            print("Вы уже вошли. Чаты выбираются в окне программы: python -m app")
            return
        await qr_login(client, show_qr, ask_password)
        set_session(client.session.save())
        print("Вход выполнен. Чаты выбираются в окне программы: python -m app")
    finally:
        await client.disconnect()
