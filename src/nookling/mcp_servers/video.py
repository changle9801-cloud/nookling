# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp>=2.3", "httpx2>=2.16.0", "yt-dlp", "sherpa-onnx==1.13.8", "numpy"]
# ///
"""看视频: a small MCP server so members can search and "watch" online videos.

Run it with ``uv run --script video.py`` (uv builds its own small environment from the
header above). Two tools:

- search_videos: find videos on YouTube or Bilibili by keyword (yt-dlp, no download).
- watch_video: download a low-resolution copy, transcribe the speech with SenseVoice
  (sherpa-onnx, local, offline) and grab a few frames; returns the transcript and pictures.

Settings come from environment variables:
    SENSEVOICE_DIR     folder with model.int8.onnx (or model.onnx) and tokens.txt
                       (default: ~/.nookling/speech/sensevoice; the home passes where it set it)
    SILERO_VAD         silero_vad.onnx used to cut the audio into speech segments
                       (default: ~/.nookling/speech/silero_vad.onnx)
    FFMPEG             ffmpeg executable (default: ffmpeg on PATH)
    VIDEO_MAX_MINUTES  how much of a video it watches: a longer one, only its start (default 30)
    VIDEO_PROXY        proxy for yt-dlp, e.g. http://127.0.0.1:7890 (default: none / system env)
    VIDEO_COOKIES      a cookies.txt (Netscape format) for sites that want a login, e.g. Bilibili search

Nothing is kept: downloads go to a temporary folder that is deleted after each video.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

HOME = Path.home()
# The home says where (设置 → 环境, lively.md, 111); by itself, the home's usual data folder.
MODEL_DIR = Path(os.environ.get("SENSEVOICE_DIR") or HOME / ".nookling" / "speech" / "sensevoice")
VAD_MODEL = Path(os.environ.get("SILERO_VAD") or HOME / ".nookling" / "speech" / "silero_vad.onnx")
FFMPEG = os.environ.get("FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"
MAX_MINUTES = float(os.environ.get("VIDEO_MAX_MINUTES") or 30)
PROXY = os.environ.get("VIDEO_PROXY") or ""
COOKIES = os.environ.get("VIDEO_COOKIES") or ""
MAX_TRANSCRIPT = 8000  # characters handed back; the rest is cut
SAMPLE_RATE = 16000
# A low-resolution copy. An upright video's height is its long side (the lowest is 640 and up), so its width counts too;
# failing all that, whatever is smallest: a site with separate video and audio has no "b" to fall back on.
SMALL = "bv*[height<=480]+ba/bv*[width<=480]+ba/b[height<=480]/wv*+ba/b"
# Words of a failure that is the network's, not the video's: tried once more before she is told.
SHAKY = ("timed out", "timeout", "ssl", "eof occurred", "connection", "reset by peer", "temporarily")
AGAIN_AFTER = 3.0  # seconds

server = MCPServer("看视频")
_recognizer = None
_vad_config = None


def _ydl_options(**extra) -> dict:
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "ffmpeg_location": FFMPEG}
    if PROXY:
        opts["proxy"] = PROXY
    if COOKIES:
        opts["cookiefile"] = COOKIES
    opts.update(extra)
    return opts


@contextmanager
def _downloader(**extra):
    """yt-dlp saves its cookie jar on close. Its private copy must not overwrite a newer QR login."""
    import yt_dlp

    with tempfile.TemporaryDirectory(prefix="video-cookies-") as folder:
        options = _ydl_options(**extra)
        if COOKIES:
            copied = Path(folder) / "cookies.txt"
            source = Path(COOKIES)
            if source.is_file():
                with os.fdopen(os.open(copied, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
                    file.write(source.read_bytes())
            options["cookiefile"] = str(copied)
        with yt_dlp.YoutubeDL(options) as downloader:
            yield downloader


def _problem(e: Exception) -> str:
    """A short reason for the model, instead of a traceback."""
    text = str(e).replace("ERROR: ", "").strip()
    if "412" in text and "bili" in text.lower():
        return "B 站拒绝了没登录的搜索（HTTP 412）。可以换 YouTube 搜，或者直接给 B 站视频链接。"
    if "not a bot" in text:
        return (
            "YouTube 要确认不是机器人，没登录看不了：要等主人在工具页给 YouTube 导入 cookies。"
            "报修过一次就够了，先去 B 站看。"
        )
    if _shaky(text):
        return "网络不稳，连接断了，没看成。不是视频坏了，过一阵再试。"
    return text.splitlines()[0][:300] if text else type(e).__name__


@server.tool()
def search_videos(query: str, site: str = "youtube", limit: int = 5) -> str:
    """Search videos by keyword. site is "youtube" or "bilibili". Returns titles, links, channels and lengths.

    Use it to find something worth watching, then call watch_video with a link.
    """
    limit = max(1, min(int(limit), 10))
    prefix = "bilisearch" if site.lower().startswith("bili") else "ytsearch"
    try:
        with _downloader(extract_flat=True) as ydl:
            info = ydl.extract_info(f"{prefix}{limit}:{query}", download=False)
    except Exception as e:  # noqa: BLE001 - network, site changes, logins
        return f"搜索失败：{_problem(e)}"
    lines = []
    for e in (info or {}).get("entries") or []:
        url = e.get("url") or e.get("webpage_url") or ""
        if url and not url.startswith("http") and prefix == "ytsearch":
            url = f"https://www.youtube.com/watch?v={e.get('id')}"
        minutes = f"{(e.get('duration') or 0) / 60:.0f} 分钟" if e.get("duration") else "时长未知"
        views = f"，{e['view_count']} 次观看" if e.get("view_count") else ""
        title = e.get("title") or "（标题没拿到，看了才知道）"
        lines.append(f"- {title}（{e.get('channel') or e.get('uploader') or '未知作者'}，{minutes}{views}）\n  {url}")
    return "\n".join(lines) or "没找到相关视频。"


@server.tool()
def watch_video(url: str, frames: int = 4) -> list:
    """Watch a video: returns its title, channel, description, the transcript of what is said
    (speech recognised locally) and a few frames from across the video.

    Of a long video only the start is watched (30 minutes by default).
    """
    frames = max(0, min(int(frames), 6))
    work = Path(tempfile.mkdtemp(prefix="watch-"))
    try:
        return _again(lambda: _watch(url, frames, work))
    except Exception as e:  # noqa: BLE001 - network, site changes, missing model
        return [f"没看成：{_problem(e)}"]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _shaky(text: str) -> bool:
    text = text.lower()
    return any(word in text for word in SHAKY)


def _again(watch):
    """A dropped connection is tried once more: on a poor line most of them come through the second time."""
    try:
        return watch()
    except Exception as e:  # noqa: BLE001 - only the network's failures are tried again
        if not _shaky(str(e)):
            raise
    time.sleep(AGAIN_AFTER)
    return watch()


def _watch(url: str, frames: int, work: Path, *, transcribe: bool = True, platform: str = "") -> list:
    if platform:
        check_url(url, platform)
    for old in work.iterdir():  # what a dropped try left behind is not to be watched
        if old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
        else:
            old.unlink(missing_ok=True)
    opts = dict(
        format=SMALL,
        outtmpl=str(work / "video.%(ext)s"),
        merge_output_format="mp4",
    )
    with _downloader(**opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if platform:
            check_url(info.get("webpage_url") or url, platform)
        duration = whole = float(info.get("duration") or 0)
        if duration > MAX_MINUTES * 60:  # a long one: its start, as she would watch a bit of a lecture
            from yt_dlp.utils import download_range_func

            duration = MAX_MINUTES * 60
            ydl.params["download_ranges"] = download_range_func(None, [(0, duration)])
        ydl.download([url])
    video = next((p for p in work.iterdir() if p.name.startswith("video.")), None)
    if video is None:
        return ["视频没能下载下来。"]

    transcript = _transcribe(video) if transcribe else ""
    transcript_length = len(transcript)
    if len(transcript) > MAX_TRANSCRIPT:
        transcript = transcript[:MAX_TRANSCRIPT] + "……（后面太长，省略了）"
    description = (info.get("description") or "").strip()
    pictures = [Image(data=jpg, format="jpeg") for jpg in _frames(video, duration, frames)]
    extent = (
        (f"视频共 {whole / 60:.0f} 分钟，只看了前 {MAX_MINUTES:.0f} 分钟；" if whole > duration else "")
        + (
            f"视频语音转录（本地识别，可能有错字），取得 {transcript_length} 字"
            if transcribe
            else "只抽取画面，未读取语音"
        )
        + (f"，仅保留前 {MAX_TRANSCRIPT} 字" if transcript_length > MAX_TRANSCRIPT else "")
        + (f"；抽取 {len(pictures)} 张画面，并非完整观看" if pictures else "；未读取画面")
    )
    receipt = {
        "status": "ok",
        "url": info.get("webpage_url") or url,
        "title": info.get("title") or "视频",
        "author": info.get("channel") or info.get("uploader") or "未知",
        "seconds": whole,
        "description": description[:400],
        "content": transcript,
        "read_level": extent,
    }
    return [json.dumps(receipt, ensure_ascii=False), *pictures]


def _audio(video: Path):
    import numpy as np

    raw = subprocess.run(
        [
            FFMPEG,
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _models():
    global _recognizer, _vad_config
    if _recognizer is None:
        import sherpa_onnx

        model = next((MODEL_DIR / n for n in ("model.int8.onnx", "model.onnx") if (MODEL_DIR / n).exists()), None)
        if model is None or not (MODEL_DIR / "tokens.txt").exists():
            raise RuntimeError(f"在 {MODEL_DIR} 里没找到 SenseVoice 模型（model.int8.onnx 和 tokens.txt）")
        _recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model),
            tokens=str(MODEL_DIR / "tokens.txt"),
            num_threads=4,
            use_itn=True,
            language="auto",
        )
        _vad_config = sherpa_onnx.VadModelConfig()
        _vad_config.silero_vad.model = str(VAD_MODEL)
        _vad_config.silero_vad.min_silence_duration = 0.3
        _vad_config.sample_rate = SAMPLE_RATE
    return _recognizer, _vad_config


def _transcribe(video: Path) -> str:
    import sherpa_onnx

    recognizer, vad_config = _models()
    samples = _audio(video)
    if not len(samples):
        return ""
    segments = []
    if VAD_MODEL.exists():
        vad = sherpa_onnx.VoiceActivityDetector(vad_config, buffer_size_in_seconds=60)
        window = vad_config.silero_vad.window_size
        for start in range(0, len(samples), window):
            vad.accept_waveform(samples[start : start + window])
            while not vad.empty():
                segments.append(vad.front.samples)
                vad.pop()
        vad.flush()
        while not vad.empty():
            segments.append(vad.front.samples)
            vad.pop()
    else:  # no VAD model: plain 20-second slices
        step = SAMPLE_RATE * 20
        segments = [samples[i : i + step] for i in range(0, len(samples), step)]
    texts = []
    for i in range(0, len(segments), 16):  # decode in small batches
        streams = []
        for seg in segments[i : i + 16]:
            s = recognizer.create_stream()
            s.accept_waveform(SAMPLE_RATE, seg)
            streams.append(s)
        recognizer.decode_streams(streams)
        texts += [s.result.text.strip() for s in streams]
    return "\n".join(t for t in texts if t)


def _frames(video: Path, duration: float, count: int) -> list[bytes]:
    if count < 1 or duration <= 0:
        return []
    out = []
    for i in range(count):
        at = duration * (0.08 + 0.84 * i / max(count - 1, 1))  # spread out, skipping intro and outro
        result = subprocess.run(
            [
                FFMPEG,
                "-nostdin",
                "-loglevel",
                "error",
                "-ss",
                f"{at:.1f}",
                "-i",
                str(video),
                "-frames:v",
                "1",
                "-vf",
                "scale=640:-2",
                "-q:v",
                "5",
                "-f",
                "image2",
                "-c:v",
                "mjpeg",
                "-",
            ],
            capture_output=True,
        )
        if result.returncode == 0 and result.stdout:
            out.append(result.stdout)
    return out


def check_url(url: str, platform: str) -> None:
    """One platform's card cannot be used to access another platform (or a local file)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    domains = ("youtube.com", "youtu.be") if platform == "youtube" else ("bilibili.com", "b23.tv")
    if (
        parts.scheme != "https"
        or parts.username
        or parts.password
        or parts.port not in (None, 443)
        or not any(host == d or host.endswith("." + d) for d in domains)
    ):
        raise ValueError(f"这个入口只接受 {platform} 的 HTTPS 视频链接")


def told(fn):
    """The library shows a member nothing of a failure but ToolError's words; she should know why it didn't work."""

    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - network, site changes, missing model
            raise ToolError(_problem(e)) from e

    return wrapped


def platform_server(platform: str, allowed: set[str] | None = None) -> MCPServer:
    if platform not in ("youtube", "bilibili"):
        raise ValueError("不认识的视频平台")
    result = MCPServer("YouTube" if platform == "youtube" else "Bilibili")

    def search(query: str, limit: int = 5) -> str:
        """搜索这个平台的视频，返回候选标题和链接。需要关键词；这不是首页推荐。"""
        if platform == "bilibili":
            return json.dumps(bili_client().search(query, limit), ensure_ascii=False)
        found = search_videos(query, platform, limit)
        if found.startswith("搜索失败："):
            raise RuntimeError(found)
        return found

    def hear(url: str) -> list:
        """读取视频的语音转写、标题和简介。只听语音，不返回画面；长视频只听前 30 分钟。"""
        return read(url, 0, True)

    def see(url: str, frames: int = 4) -> list:
        """抽取视频的几张画面，最多 6 张；不识别语音，也不表示完整观看。"""
        return read(url, max(1, min(6, frames)), False)

    def read(url: str, frames: int, transcribe: bool) -> list:
        check_url(url, platform)
        with tempfile.TemporaryDirectory(prefix=f"{platform}-") as folder:
            return _again(lambda: _watch(url, frames, Path(folder), transcribe=transcribe, platform=platform))

    def bili_client():
        if __package__:
            from .bilibili import Client
        else:
            from bilibili import Client
        return Client(COOKIES)

    def browse_videos(page: int = 1, limit: int = 6) -> dict:
        """随便刷一批 B 站首页推荐，无需关键词。返回标题、UP主、时长和链接；next_page 可以换一批。

        推荐列表不代表已经观看。感兴趣才听语音、看画面或看评论，也可以直接跳过。
        """
        return bili_client().recommendations(page, limit)

    def read_video_comments(video: str, cursor: str = "", sort: str = "hot", limit: int = 6) -> dict:
        """阅读 B 站视频的部分评论与楼中楼回复。video 用推荐里的链接或 BV 号。

        sort=hot 看热评，new 看最新评论；cursor 原样使用返回的 next_cursor。不会发表评论。
        """
        return bili_client().comments(video, cursor, sort, limit)

    functions = [
        ("search_videos", "搜索视频", search),
        ("watch_video", "语音转写", hear),
        ("view_video_frames", "查看视频画面", see),
    ]
    if platform == "bilibili":
        functions += [
            ("browse_videos", "刷推荐视频", browse_videos),
            ("read_video_comments", "阅读视频评论", read_video_comments),
        ]
    for name, title, function in functions:
        if allowed is None or name in allowed:
            result.add_tool(told(function), name=name, title=title, annotations=ToolAnnotations(read_only_hint=True))
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--platform", choices=("bilibili", "youtube"))
    args = parser.parse_args()
    for logger_name in ("httpx", "httpx2"):
        logging.getLogger(logger_name).setLevel(logging.WARNING)
    allowed = json.loads(os.environ["NOOKLING_ALLOWED_TOOLS"]) if "NOOKLING_ALLOWED_TOOLS" in os.environ else None
    (platform_server(args.platform, set(allowed) if allowed is not None else None) if args.platform else server).run()
