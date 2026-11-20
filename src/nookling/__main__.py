"""``nookling``: open the home and serve its page."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import sys
import webbrowser
from pathlib import Path

import uvicorn

from . import datadir, door, oldhome, owner, photos
from .app import create_app, is_loopback, new_setup_code
from .db import Database, SchemaError

PORT = 8790


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="nookling", description="Nookling · 小窝：AI 伙伴的家")
    parser.add_argument(
        "--data-dir",
        type=Path,
        help=f"数据放在哪（默认读环境变量 {datadir.ENV}，没设时为 {datadir.DEFAULT}）",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听的地址（默认只有本机能打开）")
    parser.add_argument("--port", type=int, default=PORT, help=f"端口（默认 {PORT}）")
    parser.add_argument("--no-browser", action="store_true", help="启动时不打开浏览器")
    parser.add_argument(
        "--wait-for-owner",
        action="store_true",
        help="开机自启用：等主人打开网页或说话，家里才开始活动，之前不调用任何模型",
    )
    parser.add_argument("--reset-password", action="store_true", help="忘了密码：设一个新的（所有设备都要重新登录）")
    parser.add_argument(
        "--import-old",
        type=Path,
        metavar="旧数据文件夹",
        help="把旧家（以前的那个项目）搬进来：先只看一遍会搬什么，加 --yes 才真的搬。旧文件夹只读不改",
    )
    parser.add_argument("--yes", action="store_true", help="和 --import-old 一起用：真的搬")
    parser.add_argument(
        "--catch-up", action="store_true", help="和 --import-old 一起用：只搬上次导入以后旧家里新说的话、记的事、做的事"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # piped on Windows they would be the locale's code page, not UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    try:
        data_dir = datadir.resolve(args.data_dir)
        db = Database.open(data_dir)
    except (datadir.DataDirError, SchemaError) as e:
        print(f"启动不了：{e}", file=sys.stderr)
        sys.exit(2)

    if args.import_old:
        try:
            _import_old(db, args.import_old, args.yes, args.catch_up)
        finally:
            db.close()
        return

    if args.reset_password:
        try:
            _reset_password(db)
        finally:
            db.close()
        return

    local = is_loopback(args.host)
    url = f"http://{args.host if local else '127.0.0.1'}:{args.port}"
    code = new_setup_code()
    # Said in English and in Chinese: whoever reads this console has not picked a language yet.
    print(f"Nookling: {url} · data: {data_dir}", flush=True)
    if not owner.is_set_up(db):
        print(
            f"Setup code: {code} (the setup wizard asks for it when opened from another device, Docker included)\n"
            f"设置码：{code}（不是在这台电脑上打开时，包括 Docker，设置向导要它）",
            flush=True,
        )
    if not local:
        print(
            f"Listening on {args.host}: whether other devices can reach it depends on port mapping (Docker) and the "
            "firewall. The password crosses the network in plain text unless HTTPS is in front; only open it on a "
            f"network you trust.\n正在 {args.host} 上监听：别的设备能不能打开，取决于端口映射（Docker）和防火墙。"
            "密码是明文传的，除非前面有 HTTPS（反向代理）；只在信得过的网络里开放。",
            flush=True,
        )
    photos.start(data_dir, args.port)
    door.start(db, args.wait_for_owner)
    app = create_app(db, code)
    # Where the small one on the desktop finds the home, on this computer (desktop_pet.py)
    near = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
    app.state.home_url = f"http://{'[' + near + ']' if ':' in near else near}:{args.port}"
    try:
        asyncio.run(_serve(app, args.host, args.port, None if args.no_browser else url))
    except KeyboardInterrupt:
        pass
    finally:
        db.close()


async def _serve(app, host: str, port: int, open_url: str | None) -> None:
    """Serve until stopped; open the page once the server is really listening."""
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="info"))
    task = asyncio.create_task(server.serve())
    while not server.started and not task.done():
        await asyncio.sleep(0.05)
    if server.started and open_url:
        webbrowser.open(open_url)
    await task


def _import_old(db: Database, old: Path, write: bool, catch_up: bool = False) -> None:
    """Show (or carry out) the import; only the new home's database is written, and only with --yes."""
    try:
        report = (oldhome.catch_up if catch_up else oldhome.run)(db, old, write=write)
    except oldhome.CannotImport as e:
        print(f"搬不了：{e}", file=sys.stderr)
        sys.exit(2)
    print("搬好了：" if write else f"从 {old} 会搬过来（这次只是看一遍，什么都没写）：")
    print("\n".join(report.lines()))
    if not write:
        print("\n看着没问题，就停掉 Nookling，加上 --yes 再运行一次。")


def _reset_password(db: Database) -> None:
    if not owner.is_set_up(db):
        print("这个家还没设置过，直接启动、打开页面跟着向导走就行。")
        return
    first = getpass.getpass("新密码：")
    if getpass.getpass("再输一遍：") != first:
        print("两次不一样，密码没改。", file=sys.stderr)
        sys.exit(2)
    try:
        owner.reset_password(db, first)
    except owner.OwnerError as e:
        print(f"密码没改：{e}", file=sys.stderr)
        sys.exit(2)
    print("密码改好了。所有设备都要用新密码重新登录。")


if __name__ == "__main__":
    main()
