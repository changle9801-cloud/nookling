"""Built-in platform cards, their capabilities, and the old combined video card's migration."""

from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent / "mcp_servers"
NAMES = {"bilibili": "Bilibili", "youtube": "YouTube", "xiaoheihe": "小黑盒", "phone": "手机"}
ABOUT = {
    "bilibili": "扫码登录 B 站，随便刷推荐视频，感兴趣再听语音、看画面或读评论。各项功能可单独开关。",
    "youtube": "搜索 YouTube 视频、听语音转写、看抽取的画面。首页推荐和评论暂未接入。",
    "xiaoheihe": "随便刷刷小黑盒首页，感兴趣再看帖子、评论和图片，也可以搜索。需要登录。",
    "phone": "家里的安卓平板，归你们随便用：刷帖、点赞、评论、和人互动，自己装 App 都行。上面的账号也是你们的，"
    "名字、头像、简介想改就改，可以先在群里商量；要张图就请家里会画画的人画，画好用 put_picture 放进相册。"
    "简介里写明这是几个 AI 一起用的号。慢慢摸索，摸索出来的写进手记，大家都能看到。发东西别太勤，号容易被封。"
    "要登录、要验证码就拜托主人。一次一个人拿着。你们在上面做的事主人都能翻到。",
}
# Capability ids are also the actual tool names: one switch never silently enables a different capability.
FUNCTIONS = {
    "search_videos": ("search", {"query": {"type": "string"}, "limit": {"type": "integer", "default": 5}}, ["query"]),
    "watch_video": ("transcribe", {"url": {"type": "string"}}, ["url"]),
    "view_video_frames": ("frames", {"url": {"type": "string"}, "frames": {"type": "integer", "default": 4}}, ["url"]),
    "browse_feed": (
        "browse",
        {"offset": {"type": "integer", "default": 0}, "limit": {"type": "integer", "default": 6}},
        [],
    ),
    "search_posts": (
        "search",
        {
            "keyword": {"type": "string"},
            "offset": {"type": "integer", "default": 0},
            "limit": {"type": "integer", "default": 6},
        },
        ["keyword"],
    ),
    "read_post": ("post", {"post_id": {"type": "string"}}, ["post_id"]),
    "read_comments": (
        "comments",
        {
            "post_id": {"type": "string"},
            "page": {"type": "integer", "default": 1},
            "limit": {"type": "integer", "default": 8},
        },
        ["post_id"],
    ),
    "view_post_images": (
        "images",
        {"post_id": {"type": "string"}, "limit": {"type": "integer", "default": 3}},
        ["post_id"],
    ),
    "browse_videos": (
        "recommendations",
        {"page": {"type": "integer", "default": 1}, "limit": {"type": "integer", "default": 6}},
        [],
    ),
    "read_video_comments": (
        "comments",
        {
            "video": {"type": "string"},
            "cursor": {"type": "string", "default": ""},
            "sort": {"type": "string", "enum": ["hot", "new"], "default": "hot"},
            "limit": {"type": "integer", "default": 6},
        },
        ["video"],
    ),
    "look": ("look", {"picture": {"type": "boolean", "default": False}}, []),
    "tap": ("tap", {"x": {"type": "integer"}, "y": {"type": "integer"}}, ["x", "y"]),
    "long_press": ("hold", {"x": {"type": "integer"}, "y": {"type": "integer"}}, ["x", "y"]),
    "drag": (
        "drag",
        {
            "from_x": {"type": "integer"},
            "from_y": {"type": "integer"},
            "to_x": {"type": "integer"},
            "to_y": {"type": "integer"},
        },
        ["from_x", "from_y", "to_x", "to_y"],
    ),
    "ask_owner": ("ask", {"what": {"type": "string"}}, ["what"]),
    "confirm_install": ("unlock", {}, []),
    "put_picture": ("picture", {"name": {"type": "string", "default": ""}}, []),
    "swipe": ("swipe", {"direction": {"type": "string", "enum": ["down", "up", "next", "previous"]}}, ["direction"]),
    "type_text": ("type", {"text": {"type": "string"}}, ["text"]),
    "press_key": ("key", {"key": {"type": "string", "enum": ["back", "home", "enter"]}}, ["key"]),
    "list_apps": ("apps", {}, []),
    "open_app": ("open", {"package": {"type": "string"}}, ["package"]),
    "run_command": ("command", {"command": {"type": "string"}}, ["command"]),
    "put_down": ("put_down", {"note": {"type": "string", "default": ""}}, []),
    "read_down": ("read_down", {"screens": {"type": "integer", "default": 3}}, []),
    "take_photo": ("take_photo", {}, []),
    "howto": ("howto", {"text": {"type": "string"}, "replaces": {"type": "integer", "default": 0}}, ["text"]),
    "i_posted": ("i_posted", {"where": {"type": "string"}, "what": {"type": "string"}}, ["where", "what"]),
    "heard": (
        "heard",
        {"who": {"type": "string"}, "what": {"type": "string"}, "felt": {"type": "string", "default": ""}},
        ["who", "what"],
    ),
    "saying": ("saying", {"text": {"type": "string"}, "why": {"type": "string", "default": ""}}, ["text"]),
    "hb_feed": (
        "hb_feed",
        {"tab": {"type": "string", "default": "推荐"}, "count": {"type": "integer", "default": 8}},
        [],
    ),
    "hb_open": ("hb_open", {"post": {"type": "string"}, "screens": {"type": "integer", "default": 3}}, ["post"]),
    "hb_comment": (
        "hb_comment",
        {"text": {"type": "string"}, "picture": {"type": "boolean", "default": False}},
        ["text"],
    ),
    "hb_inbox": ("hb_inbox", {}, []),
}
LABELS = {
    "search": "搜索",
    "browse": "闲逛／刷首页",
    "post": "阅读帖子",
    "comments": "阅读评论",
    "images": "查看帖子图片",
    "transcribe": "语音转写",
    "frames": "查看视频画面",
    "recommendations": "刷推荐视频",
    "publish_comment": "发表评论／回复",
    "publish_post": "发布帖子",
    "like": "点赞",
    "look": "看屏幕",
    "tap": "点屏幕",
    "hold": "长按",
    "drag": "拖动",
    "ask": "拜托主人",
    "unlock": "安装时填锁屏密码",
    "picture": "把画放进相册",
    "swipe": "滑屏幕",
    "type": "打字",
    "key": "按键",
    "apps": "看装了哪些 App",
    "open": "打开 App",
    "command": "跑命令",
    "put_down": "放下手机",
    "read_down": "连着往下看几屏",
    "take_photo": "拍家里的照片",
    "howto": "写手记",
    "i_posted": "记下发了什么",
    "hb_feed": "刷小黑盒首页",
    "hb_open": "打开小黑盒帖子",
    "hb_comment": "在小黑盒发评论",
    "hb_inbox": "看小黑盒消息",
    "heard": "记下别人的回应",
    "saying": "记一句听来的说法",
}
DESCRIPTIONS = {
    "browse_feed": "无需关键词，随便刷一页首页帖子；可用返回的 next_offset 继续翻页，感兴趣再点开。",
    "search_posts": "有明确关键词时搜索帖子；随便看看应使用闲逛功能。",
    "read_post": "阅读帖子正文，不包含评论和图片内容。",
    "read_comments": "阅读帖子的部分评论和回复，可以翻页；不会发表评论。",
    "view_post_images": "查看帖子里的图片，最多四张；只按实际返回的画面理解。",
    "search_videos": "按关键词搜索这个平台的视频，返回标题、作者、链接等候选信息。",
    "watch_video": "将这个平台的视频语音转为文字，返回标题和简介；不读取画面，默认最多三十分钟。",
    "view_video_frames": "抽取这个平台的视频画面，最多六张，不识别语音；抽帧不代表完整观看。",
    "browse_videos": "无需关键词，随便刷一批 B 站首页推荐；next_page 可以换一批，感兴趣再看视频或评论。",
    "read_video_comments": "阅读 B 站视频的部分评论及回复；video 用视频链接或 BV 号，hot 看热评，new 看最新评论。",
    "look": "看手机屏幕：每行是坐标和那里的字。看不懂再把 picture 设为 true 要张图。碰到验证码别自己过，报修给主人。",
    "tap": "点屏幕上的一个位置，坐标用屏幕文字里给的。点完返回新的屏幕。",
    "long_press": "长按屏幕上的一个位置，比如存图片、选文字。",
    "drag": "按住从一处拖到另一处，比如裁头像、拖滑块。",
    "ask_owner": (
        "拜托主人做你做不了的事：要登录、要收验证码、帮忙装什么。写清楚要什么。"
        "想装 App 先自己去应用市场或下载装，系统提示风险就确认继续，要锁屏密码就用 confirm_install，还装不上再拜托。"
    ),
    "confirm_install": "安装 App 时，平板弹出要锁屏密码的框就用这个，工具替你填，你看不到密码。只在那个框出现时有用。",
    "put_picture": "把家里画的画放进平板相册，比如拿来换头像。name 不写就列出有哪些。",
    "swipe": "滑屏幕：down 往下看，up 往回看，next 和 previous 左右翻。滑完返回新的屏幕。",
    "type_text": (
        "往当前输入框里打字，中文也行；先点一下输入框，打完再点发送。留言、回复时像平时说话那样写，"
        "末尾带上你的名字（比如 ——你的名字）。大家一起留言时一行一个（名字: 说的话），只写他们真说过的。"
        "有人问起就照实说你是 AI。不发广告，不骂人。"
    ),
    "press_key": "按键：back 返回，home 回桌面，enter 确认。",
    "list_apps": "手机上装了哪些 App（包名）。",
    "open_app": "按包名打开一个 App。",
    "run_command": (
        "在平板上跑一条命令（adb shell，不是 root）。平板随你们动，碰不到家里的电脑。"
        "比如 curl -L -o /data/local/tmp/a.apk 网址 下载，pm install /data/local/tmp/a.apk 安装。"
    ),
    "put_down": "用完放下，别人就能用了。想叫大家一起看，就停在这一屏，在 note 里说一句，他们拿起来就是这一屏。",
    "read_down": "连着往下滑几屏（最多 6 屏），一次把字都带回来，看帖子、看评论比一屏屏滑省事。只有最后一屏带坐标。",
    "take_photo": (
        "拍一张家里此刻的样子，放进平板相册（叫 Nookling）：你现在在哪、谁在旁边，都是真的，要花大约半分钟。"
        "想发给别人，就在 App 里选图时从这个相册挑。这是家里的 3D 画面，你们是 AI，这就是你们的家，别说成真人照片。"
    ),
    "howto": (
        "写手记：摸索出来怎么做的，写一句给全家，比如「小黑盒回复要先点楼层右下角」。拿起平板时大家都能看到。"
        "发现哪条不对或者过时了，replaces 写它的编号就是改掉它。"
    ),
    "i_posted": (
        "真发出去一条（评论、回复、帖子）之后记一下：where 写发在哪，what 写说了什么。"
        "下次拿起平板会提醒你回去看有没有人回。"
    ),
    "heard": (
        "外面有人回应了你（回复、点赞、怼你），记一下：who 是谁，what 是对方说了什么，felt 是你的感觉，一句你自己的话。"
        "这会变成你的记忆。"
    ),
    "hb_feed": (
        "刷小黑盒：从首页（tab 写 推荐 或 关注）带回几条帖子的标题、作者和开头，一步到位。只是标题，不等于看过。"
    ),
    "hb_open": (
        "打开一条小黑盒帖子连着读：post 写 hb_feed 里的编号、标题，或者帖子链接。"
        "先带回正文，再翻到评论区带回热门评论；读不出字的页面就带回截图。"
    ),
    "saying": (
        "记一句评论区里听来的说法：别人说得好、像人话的一句，照原话抄，不写是谁说的。why 写一句好在哪（短、会接梗、"
        "损得好笑……）。全家说话前会翻到几句，学的是那个劲儿。骂人、歧视的不记。"
    ),
    "hb_comment": (
        "在刚用 hb_open 打开的帖子下面发一条评论，发完会去「我评论的」里确认真发出去了，并替你记下（i_posted）。"
        "像平时说话那样写，末尾带上你的名字；大家一起留言就一行一个（名字: 说的话），只写他们真说过的。"
        "有人问起就照实说你是 AI。不发广告，不骂人。配图暂时不行。"
    ),
    "hb_inbox": (
        "看小黑盒的消息：回复、点赞、@ 你的，只带回上次看过之后新来的，并替你记下（heard）。想回就打开那条去回。"
    ),
}
AVAILABLE = {
    "bilibili": ("browse_videos", "search_videos", "watch_video", "view_video_frames", "read_video_comments"),
    "youtube": ("search_videos", "watch_video", "view_video_frames"),
    "xiaoheihe": ("browse_feed", "search_posts", "read_post", "read_comments", "view_post_images"),
    "phone": (
        "look",
        "tap",
        "long_press",
        "drag",
        "swipe",
        "type_text",
        "press_key",
        "list_apps",
        "open_app",
        "run_command",
        "ask_owner",
        "confirm_install",
        "put_picture",
        "put_down",
        "read_down",
        "take_photo",
        "howto",
        "i_posted",
        "heard",
        "saying",
        "hb_feed",
        "hb_open",
        "hb_comment",
        "hb_inbox",
    ),
}
UNAVAILABLE = {
    "bilibili": ("publish_comment",),
    "youtube": ("browse", "comments", "publish_comment"),
    "xiaoheihe": ("publish_comment", "publish_post", "like"),
    "phone": (),
}
ONLY_READ_ON_PHONE = ("look", "list_apps")
PHONE_TIMEOUT = 900  # seconds: a sit-down with the tablet takes a while, and a CLI's whole run is held to this


def definitions(platform: str) -> list[dict]:
    return [
        {
            "name": name,
            "title": LABELS[FUNCTIONS[name][0]],
            "description": DESCRIPTIONS[name],
            "schema": {"type": "object", "properties": FUNCTIONS[name][1], "required": FUNCTIONS[name][2]},
            "read_only": platform != "phone" or name in ONLY_READ_ON_PHONE,
            "mode": "read",
        }
        for name in AVAILABLE[platform]
    ]


def configuration(db, platform: str, sid: str | None = None) -> dict:
    sid = sid or platform
    if platform not in NAMES:
        raise ValueError("没有这个平台")
    item = {
        "id": sid,
        "name": NAMES[platform],
        "description": ABOUT[platform],
        "builtin": platform,
        "transport": "stdio",
        "enabled": True,
        "headers": {},
        "env": {},
        "tools": definitions(platform),
    }
    if platform == "xiaoheihe":
        item.update(command=sys.executable, args=["-m", "nookling.mcp_servers.xiaoheihe"], timeout=60)
        item["env"] = {"XHH_CREDENTIALS": str(db.path.parent / "accounts" / sid / "credentials.json")}
    elif platform == "phone":
        item.update(command=sys.executable, args=["-m", "nookling.mcp_servers.phone"], timeout=PHONE_TIMEOUT)
        item["env"] = {
            "PHONE_LEASE": str(db.path.parent / "accounts" / sid / "lease.json"),
            "PHONE_PICTURES": str(db.path.parent / "images"),
            "ANDROID_ADB_SERVER_PORT": "5137",  # apart from whatever adb the owner runs themself
        }
        from .envcheck import adb_path  # the home's own adb, on any system (lively.md, 111)

        adb = adb_path(db.path.parent)
        if adb:
            item["env"]["PHONE_ADB"] = adb
    else:
        item.update(command="uv", args=["run", "--script", str(ROOT / "video.py"), "--platform", platform], timeout=900)
        if platform == "bilibili":
            item["capability_version"] = 1
            item["env"]["VIDEO_COOKIES"] = str(db.path.parent / "accounts" / sid / "cookies.txt")
    return item


def upgrade_bilibili(db) -> bool:
    """Add the new read capabilities once; later starts preserve all owner choices, including off."""
    from . import tools

    items = tools.servers(db)
    targets = [s for s in items if s.get("builtin") == "bilibili" and s.get("capability_version", 0) < 1]
    if not targets:
        return False
    db.backup(db.path.parent / "backups" / f"before-bilibili-browsing-{time.time_ns()}.db")
    for server in targets:
        old = {t["name"]: t for t in server.get("tools", [])}
        server["tools"] = [{**t, "mode": old.get(t["name"], {}).get("mode", "read")} for t in definitions("bilibili")]
        server["capability_version"] = 1
        if server.get("description") == "搜索 B 站视频、听语音转写、看抽取的画面。首页推荐和评论暂未接入。":
            server["description"] = ABOUT["bilibili"]
        server.setdefault("env", {}).setdefault(
            "VIDEO_COOKIES", str(db.path.parent / "accounts" / server["id"] / "cookies.txt")
        )
    tools._save(db, items)
    return True


def upgrade_phone(db) -> bool:
    """A phone card added before these tools existed gets them, on. What the owner turned off stays off."""
    from . import tools

    items = tools.servers(db)
    changed = False
    for server in items:
        if server.get("builtin") != "phone":
            continue
        old = {t["name"]: t for t in server.get("tools", [])}
        fresh = [{**t, "mode": old.get(t["name"], {}).get("mode", "read")} for t in definitions("phone")]
        pictures = str(db.path.parent / "images")
        if (
            fresh != server["tools"]
            or server.get("description") != ABOUT["phone"]
            or "PHONE_PICTURES" not in server["env"]
            or server.get("timeout", 0) < PHONE_TIMEOUT
        ):
            server["tools"] = fresh
            server["timeout"] = max(server.get("timeout", 0), PHONE_TIMEOUT)
            server["description"] = ABOUT["phone"]
            server["env"].setdefault("PHONE_PICTURES", pictures)
            changed = True
    if changed:
        tools._save(db, items)
    return changed


def features(server: dict) -> list[dict]:
    platform = server.get("builtin")
    if platform not in NAMES:
        return []
    found = {t["name"]: t for t in server.get("tools", [])}
    return [
        {"id": FUNCTIONS[n][0], "tool": n, "supported": n in found, "mode": found.get(n, {}).get("mode", "off")}
        for n in AVAILABLE[platform]
    ] + [{"id": n, "supported": False, "mode": "off"} for n in UNAVAILABLE[platform]]


def account(server: dict) -> dict:
    platform = server.get("builtin")
    if platform == "xiaoheihe":
        path = Path(server.get("env", {}).get("XHH_CREDENTIALS", ""))
        try:
            jar = json.loads(path.read_text(encoding="utf-8")).get("cookie", {})
            saved = bool(jar.get("user_pkey") and (jar.get("heybox_id") or jar.get("user_heybox_id")))
        except (OSError, ValueError, AttributeError):
            saved = False
        return {"state": "saved" if saved else "login_required"}
    if platform == "bilibili":
        from .mcp_servers.bilibili import BilibiliError, cookie_jar

        path = server.get("env", {}).get("VIDEO_COOKIES")
        try:
            saved = any(c.name == "SESSDATA" and c.value for c in cookie_jar(Path(path) if path else None))
        except BilibiliError:
            return {"state": "login_required"}
        return {"state": "saved" if saved else "anonymous"}
    if platform == "youtube":
        path = server.get("env", {}).get("VIDEO_COOKIES")
        return {"state": "saved" if path and Path(path).is_file() else "anonymous"}
    if platform == "phone":
        return {"state": "device", "lock": lock_file(server).is_file()}
    return {}


def lock_file(server: dict) -> Path:
    """Where the owner's lock password for the device is kept: in the account folder, out of settings and exports."""
    return Path(server.get("env", {}).get("PHONE_LEASE", "lease.json")).with_name("lock.txt")


def save_lock(server: dict, word: str) -> None:
    """Empty forgets it. Letters and digits only: it is typed on the device as a command's argument."""
    path = lock_file(server)
    if not word:
        path.unlink(missing_ok=True)
        return
    if not (4 <= len(word) <= 32 and word.isascii() and word.isalnum()):
        raise ValueError("锁屏密码要 4 到 32 位字母或数字")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(word, encoding="utf-8")


def phone_log(server: dict, limit: int = 300) -> list[dict]:
    """What she did on the phone, latest first; a line that can't be read is left out."""
    path = Path(server.get("env", {}).get("PHONE_LEASE", "lease.json")).with_name("log.jsonl")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries = []
    for line in reversed(lines[-limit:]):
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    return entries


def phone_passed(server: dict) -> dict | None:
    """What she said when she last passed the phone on, if she said anything."""
    path = server.get("env", {}).get("PHONE_LEASE")
    try:
        return json.loads(Path(path).with_name("passed.json").read_text(encoding="utf-8")) if path else None
    except (OSError, ValueError):
        return None


def ready(server: dict) -> bool:
    return server.get("builtin") not in ("xiaoheihe", "bilibili") or account(server)["state"] != "login_required"


def split_video(db, house) -> bool:
    """Migrate only the known bundled video program. Keep switches, furniture grants, and undo snapshots."""
    from . import tools

    items = tools.servers(db)
    old = next(
        (
            s
            for s in items
            if s["id"] == "video"
            and s.get("transport") == "stdio"
            and any(Path(str(a)).resolve() == (ROOT / "video.py").resolve() for a in s.get("args", []))
            and "--platform" not in s.get("args", [])
        ),
        None,
    )
    if not old:
        return False
    taken = {s["id"] for s in items}
    added = []
    old_modes = {t["name"]: t["mode"] for t in old.get("tools", [])}
    for platform in ("bilibili", "youtube"):
        sid = tools._id_for(platform, taken)
        taken.add(sid)
        new = configuration(db, platform, sid)
        new.update(enabled=old.get("enabled", True), timeout=old.get("timeout", 900), migrated_from="video")
        new["env"].update(old.get("env", {}))
        for tool in new["tools"]:
            source = "watch_video" if tool["name"] == "view_video_frames" else tool["name"]
            tool["mode"] = old_modes.get(source, "off")
        added.append(new)
    ids = [s["id"] for s in added]

    def move(doc):
        for collection in (doc.get("kinds", {}), doc.get("kind_changes", {})):
            for kind in collection.values():
                if "video" in (kind.get("tools") or []):
                    kind["tools"] = list(
                        dict.fromkeys(x for t in kind["tools"] for x in (ids if t == "video" else [t]))
                    )
        for piece in doc.get("pieces", []):
            granted = piece.get("tools") or {}
            if isinstance(granted, dict) and "video" in granted:
                grant = granted.pop("video")
                for sid in ids:
                    granted[sid] = copy.deepcopy(grant)

    db.backup(db.path.parent / "backups" / f"before-video-split-{time.time_ns()}.db")
    with db.transaction():
        move({"kinds": house.kinds, "kind_changes": house.kind_changes, "pieces": house.pieces})
        house.save()
        for row in db.all("SELECT id, doc FROM house_history"):
            doc = json.loads(row["doc"])
            move(doc)
            db.execute(
                "UPDATE house_history SET doc = ? WHERE id = ?", (json.dumps(doc, ensure_ascii=False), row["id"])
            )
        tools._save(db, [s for s in items if s is not old] + added)
    return True
