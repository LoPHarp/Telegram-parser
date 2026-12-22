"""Telegram Bot API. The only part of the app that sends anything."""
import asyncio
import json
import re

import httpx

from .i18n import tr

TOKEN_FORMAT = re.compile(r"\d+:[A-Za-z0-9_-]+")


class BotUnavailable(Exception):
    """No network, a server error or a long rate limit: try again later."""


class BotError(Exception):
    """Telegram refused the request itself."""

    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


class Bot:
    def __init__(self, token: str, client: httpx.AsyncClient | None = None, attempts: int = 3):
        if not TOKEN_FORMAT.fullmatch(token):
            raise BotError(tr("Это не похоже на токен бота"), 401)
        self._url = f"https://api.telegram.org/bot{token}/"
        self.client = client or httpx.AsyncClient()
        self.attempts = attempts

    async def call(self, method: str, params: dict | None = None, files: dict | None = None,
                   timeout: float = 30):
        params = params or {}
        for attempt in range(self.attempts):
            if files:  # multipart: nested values travel as JSON strings
                body = {"data": {k: v if isinstance(v, str) else json.dumps(v)
                                 for k, v in params.items()}, "files": files}
            else:
                body = {"json": params}
            try:
                response = await self.client.post(self._url + method, timeout=timeout, **body)
                answer = response.json()
            except (httpx.HTTPError, ValueError) as e:
                # `from None`: the original error carries the URL, and the URL carries the token
                raise BotUnavailable(f"{method}: {type(e).__name__}") from None
            if answer.get("ok"):
                return answer["result"]
            code = answer.get("error_code", response.status_code)
            if code == 429 and attempt + 1 < self.attempts:
                await asyncio.sleep(answer.get("parameters", {}).get("retry_after", 1) + 1)
                continue
            if code == 429 or code >= 500:
                raise BotUnavailable(f"{method}: error {code}")
            raise BotError(f"{method}: {answer.get('description', code)}", code)

    async def close(self) -> None:
        await self.client.aclose()
