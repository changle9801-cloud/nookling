# /// script
# dependencies = ["playwright>=1.58,<2"]
# ///
"""Owner-only QR login. The browser and cookies stay on the Nookling host; agents never call this."""

import asyncio
import base64
import json
import os
import sys
import time
from pathlib import Path

URL = "https://login.xiaoheihe.cn/?origin=heybox&redirect_url=https%3A%2F%2Fwww.xiaoheihe.cn%2Fhome"


def save(path, data):
    temporary = path.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False)
    temporary.replace(path)


async def login(folder: Path, credentials: Path):
    from playwright.async_api import TimeoutError as BrowserTimeout
    from playwright.async_api import async_playwright

    state = folder / "status.json"
    save(state, {"state": "starting"})
    stage = "启动浏览器"
    try:
        async with async_playwright() as runtime:
            browser = None
            for channel in ("msedge", "chrome", None):
                try:
                    browser = await runtime.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
                    break
                except Exception:
                    continue
            if browser is None:
                save(
                    state,
                    {"state": "failed", "message": "需要在运行小窝的机器安装 Chrome/Edge，或安装 Playwright Chromium"},
                )
                return
            try:
                context = await browser.new_context(
                    viewport={"width": 1280, "height": 900},
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                )
                page = await context.new_page()
                stage = "打开登录页"
                await page.goto(URL, wait_until="domcontentloaded", timeout=45000)
                trigger = page.locator(".login-code-form__qr-trigger")
                stage = "切换扫码入口"
                try:
                    await trigger.wait_for(timeout=10000)
                    await trigger.click()
                except BrowserTimeout:
                    pass
                canvas = page.locator("canvas#login-qrcode")
                stage = "生成二维码"
                await canvas.wait_for(timeout=20000)
                until = time.time() + 240
                stage = "读取二维码"
                while time.time() < until:
                    cookies = await context.cookies()
                    jar = {
                        c["name"]: c["value"]
                        for c in cookies
                        if (c["domain"].lstrip(".") == "xiaoheihe.cn" or c["domain"].endswith(".xiaoheihe.cn"))
                        and c["name"] in ("user_pkey", "user_heybox_id", "heybox_id", "x_xhh_tokenid")
                    }
                    if jar.get("user_pkey") and (jar.get("heybox_id") or jar.get("user_heybox_id")):
                        jar.setdefault("heybox_id", jar.get("user_heybox_id"))
                        save(credentials, {"cookie": jar})
                        credentials.with_name("trouble.json").unlink(missing_ok=True)  # a new login: worth trying again
                        save(state, {"state": "saved"})
                        return
                    if await canvas.is_visible():
                        picture = folder / "qr.tmp.png"
                        # Export the QR canvas directly; screenshots can wait forever on the site's webfonts.
                        data_url = await canvas.evaluate("canvas => canvas.toDataURL('image/png')")
                        picture.write_bytes(base64.b64decode(data_url.split(",", 1)[1], validate=True))
                        picture.replace(folder / "qr.png")
                        save(state, {"state": "waiting", "expires_at": until})
                    await asyncio.sleep(2)
                save(state, {"state": "expired"})
            finally:
                await browser.close()
    except Exception:
        # Browser errors can include URLs/tokens. Return a useful, credential-free message only.
        save(state, {"state": "failed", "message": f"小黑盒未能完成「{stage}」，请检查网络后重新获取二维码"})


if __name__ == "__main__":
    asyncio.run(login(Path(sys.argv[1]), Path(sys.argv[2])))
