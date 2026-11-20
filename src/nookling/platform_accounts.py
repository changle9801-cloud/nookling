"""Owner-facing platform account setup. Login is never exposed as a member's MCP tool."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
import uuid
from pathlib import Path

from . import platforms, tools


class Accounts:
    def __init__(self, db):
        self.db = db
        self.sessions = {}

    def server(self, sid):
        server = tools.get(self.db, sid)
        if not server or server.get("builtin") not in platforms.NAMES:
            raise ValueError("没有这个平台工具")
        return server

    def start(self, sid):
        server = self.server(sid)
        if server["builtin"] not in ("xiaoheihe", "bilibili"):
            raise ValueError("这个平台请导入 cookies.txt")
        self.cancel(sid)
        program = shutil.which("uv")
        if not program:
            raise ValueError("扫码登录需要 uv，请先在运行小窝的机器安装 uv")
        path = (
            Path(server["env"]["XHH_CREDENTIALS"])
            if server["builtin"] == "xiaoheihe"
            else self.db.path.parent / "accounts" / sid / "cookies.txt"
        )
        folder = path.parent / "login" / uuid.uuid4().hex
        folder.mkdir(parents=True, mode=0o700)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen(
            [program, "run", "--script", str(platforms.ROOT / f"{server['builtin']}_login.py"), str(folder), str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )
        self.sessions[sid] = (process, folder, time.time())
        return self.status(sid)

    def status(self, sid):
        server = self.server(sid)
        session = self.sessions.get(sid)
        if not session:
            return {"state": "idle"}
        process, folder, started = session
        try:
            state = json.loads((folder / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {"state": "starting"}
        if state["state"] in ("starting", "waiting", "scanned"):
            if time.time() - started > 420:
                self.cancel(sid)
                return {"state": "expired"}
            if process.poll() is not None:
                state = {"state": "failed", "message": "扫码登录进程已结束，请检查浏览器和网络后重试"}
        if state["state"] == "saved" and server["builtin"] == "bilibili":
            path = str(folder.parent.parent / "cookies.txt")
            if server.get("env", {}).get("VIDEO_COOKIES") != path:
                tools.change(self.db, {"server": {"id": sid, "env": {**server.get("env", {}), "VIDEO_COOKIES": path}}})
        if state["state"] in ("waiting", "scanned") and (folder / "qr.png").is_file():
            state["image"] = f"/api/tools/{sid}/login/image?session={folder.name}"
        return state

    def picture(self, sid):
        if self.status(sid).get("state") not in ("waiting", "scanned"):
            raise ValueError("二维码已过期，请重新获取")
        return self.sessions[sid][1] / "qr.png"

    def cancel(self, sid):
        session = self.sessions.pop(sid, None)
        if session:
            process, folder, _ = session
            if process.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                        check=False,
                    )
                else:
                    os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
            # Only the known temporary login image; credentials are kept separately.
            (folder / "qr.png").unlink(missing_ok=True)

    def close(self):
        for sid in list(self.sessions):
            self.cancel(sid)

    def check(self, sid):
        server = self.server(sid)
        if server["builtin"] == "bilibili":
            from .mcp_servers.bilibili import Client as BilibiliClient

            return BilibiliClient(server.get("env", {}).get("VIDEO_COOKIES", "")).session()
        if server["builtin"] != "xiaoheihe":
            return platforms.account(server)
        from .mcp_servers.xiaoheihe import Client

        return Client(Path(server["env"]["XHH_CREDENTIALS"])).session()

    def video_cookies(self, sid, content: str):
        server = self.server(sid)
        if server["builtin"] not in ("bilibili", "youtube"):
            raise ValueError("这个平台使用扫码登录")
        if len(content.encode()) > 1_000_000 or "Netscape HTTP Cookie File" not in content[:200]:
            raise ValueError("请选择浏览器导出的 Netscape 格式 cookies.txt（最多 1 MB）")
        path = self.db.path.parent / "accounts" / sid / "cookies.txt"
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            file.write(content)
        tools.change(self.db, {"server": {"id": sid, "env": {**server.get("env", {}), "VIDEO_COOKIES": str(path)}}})
        return platforms.account(tools.get(self.db, sid))
