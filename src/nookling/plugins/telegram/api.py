"""The few Telegram Bot API calls the bridge makes, over plain HTTPS. A token never appears in what is said
about an error."""

from __future__ import annotations

import json
from typing import Any

import httpx2

API = "https://api.telegram.org"
transport = None  # tests put an httpx2.MockTransport here


class TelegramError(Exception):
    def __init__(self, message: str, code: int | None = None, parameters: dict | None = None):
        super().__init__(message)
        self.code = code
        self.parameters = parameters or {}


class Bot:
    def __init__(self, token: str):
        self.token = token

    def _safe(self, text: str) -> str:
        return text.replace(self.token, "<token>") if self.token else text

    async def call(self, method: str, *, wait: float = 0, files: dict | None = None, **params) -> Any:
        """One Bot API method; ``wait``: seconds Telegram may hold the request (long polling)."""
        url = f"{API}/bot{self.token}/{method}"
        fields = {k: v for k, v in params.items() if v is not None}
        options = {"transport": transport} if transport is not None else {}
        try:
            async with httpx2.AsyncClient(timeout=wait + 30, trust_env=True, **options) as client:
                if files:  # an upload: the other fields as form fields
                    form = {
                        k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for k, v in fields.items()
                    }
                    resp = await client.post(url, data=form, files=files)
                else:
                    resp = await client.post(url, json=fields)
        except httpx2.HTTPError as e:
            raise TelegramError(self._safe(f"连不上 Telegram：{e}")) from None
        try:
            data = resp.json()
        except ValueError:
            raise TelegramError(f"Telegram 回的不是 JSON（HTTP {resp.status_code}）") from None
        if not data.get("ok"):
            raise TelegramError(
                self._safe(str(data.get("description") or f"HTTP {resp.status_code}")),
                data.get("error_code"),
                data.get("parameters"),
            )
        return data.get("result")

    async def download(self, file_id: str) -> bytes:
        info = await self.call("getFile", file_id=file_id)
        url = f"{API}/file/bot{self.token}/{info['file_path']}"
        options = {"transport": transport} if transport is not None else {}
        try:
            async with httpx2.AsyncClient(timeout=60, trust_env=True, **options) as client:
                resp = await client.get(url)
        except httpx2.HTTPError as e:
            raise TelegramError(self._safe(f"下载不了：{e}")) from None
        if resp.status_code != 200:
            raise TelegramError(f"下载不了（HTTP {resp.status_code}）")
        return resp.content
