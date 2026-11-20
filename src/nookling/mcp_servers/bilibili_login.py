# /// script
# requires-python = ">=3.10"
# dependencies = ["httpx2>=2.16.0", "qrcode[pil]>=8.2,<9"]
# ///
"""Owner-only QR login using Bilibili's web login flow, without a browser or credentials in the UI."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx2

if __package__:
    from .bilibili import API, HEADERS, PASSPORT, BilibiliError, response_data, save_cookies
else:
    from bilibili import API, HEADERS, PASSPORT, BilibiliError, response_data, save_cookies


def state(folder: Path, name: str, **extra):
    path = folder / "status.tmp"
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        json.dump({"state": name, **extra}, file, ensure_ascii=False)
    path.replace(folder / "status.json")


def qr_picture(url: str, path: Path):
    import qrcode

    image = qrcode.make(url)
    image.save(path)


def login(folder: Path, destination: Path, *, transport=None, sleep=time.sleep, now=time.monotonic, picture=qr_picture):
    state(folder, "starting")
    try:
        with httpx2.Client(timeout=20, headers=HEADERS, transport=transport, follow_redirects=False) as client:
            data = response_data(client.get(f"{PASSPORT}/x/passport-login/web/qrcode/generate"))
            url, key = data.get("url", ""), data.get("qrcode_key", "")
            parts = urlsplit(url)
            if (
                parts.scheme != "https"
                or parts.hostname not in ("passport.bilibili.com", "account.bilibili.com")
                or parts.username
                or parts.password
                or parts.port not in (None, 443)
                or not key
            ):
                raise BilibiliError("B 站没有返回可用的登录二维码")
            picture(url, folder / "qr.png")
            state(folder, "waiting", expires_at=time.time() + 180)
            end = now() + 180
            while now() < end:
                data = response_data(
                    client.get(f"{PASSPORT}/x/passport-login/web/qrcode/poll", params={"qrcode_key": key})
                )
                code = data.get("code")
                if code == 0:
                    nav = response_data(client.get(f"{API}/x/web-interface/nav"))
                    if not nav.get("isLogin"):
                        raise BilibiliError("手机确认后仍未能验证登录，请重试")
                    # The web client obtains these platform-issued device cookies too; keep them with
                    # the same account jar so API reads and yt-dlp share a normal web session.
                    device = response_data(client.get(f"{API}/x/frontend/finger/spi"))
                    for name, key_name in (("buvid3", "b_3"), ("buvid4", "b_4")):
                        if isinstance(device.get(key_name), str):
                            client.cookies.set(name, device[key_name], domain=".bilibili.com", path="/")
                    save_cookies(client.cookies.jar, destination)
                    state(folder, "saved")
                    return
                if code == 86038:
                    state(folder, "expired")
                    return
                if code not in (86101, 86090):
                    raise BilibiliError("B 站未能完成扫码登录，请重新获取二维码")
                state(folder, "scanned" if code == 86090 else "waiting", expires_at=time.time() + max(0, end - now()))
                sleep(2)
            state(folder, "expired")
    except BilibiliError as error:
        state(folder, "failed", message=str(error))
    except Exception:
        # Do not include URLs, response bodies, tokens or Cookie values in errors.
        state(folder, "failed", message="B 站扫码登录未完成，请检查网络后重试")


if __name__ == "__main__":
    login(Path(sys.argv[1]), Path(sys.argv[2]))
