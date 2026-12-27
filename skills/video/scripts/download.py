"""Download videos and fetch captions via yt-dlp. Pure stdlib."""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from runtime import configure_stdio, diagnostic, run


def is_url(source: str) -> bool:
    parsed = urlparse(source)
    return (
        not source.startswith("-")
        and parsed.scheme in ("http", "https")
        and bool(parsed.netloc)
    )


def _common(directory: Path) -> list[str]:
    prefix = str(directory.resolve()).replace("%", "%%")
    return [
        "yt-dlp",
        "--no-playlist",
        "--no-simulate",
        "-o", f"{prefix}/video.%(ext)s",
        "-o", f"subtitle:{prefix}/video.%(ext)s",
        "-o", f"infojson:{prefix}/video.%(ext)s",
    ]


def _run_ytdlp(cmd: list[str]):
    result = run(cmd)
    if result.returncode != 0:
        detail = diagnostic(result.stderr)
        lower = detail.lower()
        if "403" in lower or "forbidden" in lower:
            hint = "Update yt-dlp and retry. No generic fix for 403."
        elif "429" in lower or "too many" in lower:
            hint = "Rate limited — wait and retry."
        elif any(s in lower for s in ("sign in", "login", "authentication")):
            hint = "Video requires authentication."
        else:
            hint = "Check the error and update yt-dlp."
        raise SystemExit(f"yt-dlp failed (exit {result.returncode}): {detail}\n{hint}")
    return result


def select_caption(info: dict) -> dict | None:
    """Pick the best available caption track."""
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if v and k != "live_chat"}
    auto = {k: v for k, v in (info.get("automatic_captions") or {}).items() if v and k != "live_chat"}
    lang = info.get("language")

    for kind, tracks in (("manual", manual), ("automatic", auto)):
        if not tracks:
            continue
        # Prefer the video's own language, then English, then first available
        keys = sorted(tracks.keys())
        pick = None
        if lang:
            pick = next((k for k in keys if k.startswith(lang)), None)
        if not pick:
            pick = next((k for k in keys if k.startswith("en")), None)
        if not pick:
            pick = keys[0]
        return {"key": pick, "language": pick, "kind": kind}
    return None


def fetch_captions(url: str, out_dir: Path) -> dict:
    """Fetch metadata and captions without downloading the video."""
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run-", dir=out_dir)).resolve()
    info_path = work / "video.info.json"

    result = {
        "video_path": None, "subtitle_path": None,
        "info": {"url": url}, "work_dir": str(work),
        "caption_track": None, "errors": [],
    }

    try:
        _run_ytdlp([
            *_common(work), "--skip-download",
            "--write-info-json", "--no-write-subs", "--no-write-auto-subs",
            "--", url,
        ])
        raw = json.loads(info_path.read_text(encoding="utf-8"))
        result["info"] = {
            "title": raw.get("title"),
            "uploader": raw.get("uploader") or raw.get("channel"),
            "duration": raw.get("duration"),
            "url": raw.get("webpage_url") or url,
        }
        result["info_path"] = str(info_path)

        track = select_caption(raw)
        if not track:
            return result
        result["caption_track"] = track

        _run_ytdlp([
            *_common(work), "--load-info-json", str(info_path),
            "--skip-download", "--no-write-info-json",
            "--write-subs" if track["kind"] == "manual" else "--no-write-subs",
            "--write-auto-subs" if track["kind"] == "automatic" else "--no-write-auto-subs",
            "--sub-langs", f"-all,^{re.escape(track['key'])}$",
            "--sub-format", "vtt/best", "--convert-subs", "vtt",
        ])

        subtitle = (work / f"video.{track['key']}.vtt").resolve()
        if subtitle.is_file() and subtitle.stat().st_size > 0:
            result["subtitle_path"] = str(subtitle)
        else:
            result["errors"].append("yt-dlp did not produce a caption file.")
    except SystemExit as exc:
        result["errors"].append(str(exc))
        print(f"[video] captions unavailable: {exc}", file=sys.stderr)

    return result


def download_media(url: str, out_dir: Path, *, audio_only: bool = False, context: dict | None = None) -> dict:
    """Download the actual media file."""
    context = context or {}
    work = Path(context["work_dir"]) if context.get("work_dir") else Path(tempfile.mkdtemp(prefix="run-", dir=out_dir))
    work = work.resolve()

    record = work / "final-path.jsonl"
    record.unlink(missing_ok=True)

    fmt = "ba/bestaudio" if audio_only else "bv*[height<=720]+ba/b[height<=720]/bv+ba/b"

    cmd = [
        *_common(work), "-N", "4", "-f", fmt,
        "--merge-output-format", "mp4",
        "--no-write-subs", "--no-write-auto-subs", "--write-info-json",
        "--print-to-file", "after_move:%(filepath)j", str(record).replace("%", "%%"),
    ]
    if context.get("info_path"):
        cmd += ["--load-info-json", context["info_path"]]
    else:
        cmd += ["--", url]

    _run_ytdlp(cmd)

    try:
        lines = record.read_text(encoding="utf-8").splitlines()
        value = json.loads(lines[0])
        video = Path(value).resolve()
        if not video.is_file() or video.stat().st_size == 0:
            raise ValueError()
    except (OSError, ValueError, TypeError, IndexError):
        raise SystemExit("yt-dlp did not produce a usable media file.") from None

    info = context.get("info") or {"url": url}
    return {
        **context,
        "video_path": str(video),
        "info": info,
        "work_dir": str(work),
    }


def resolve_local(path: str) -> dict:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise SystemExit(f"File not found: {p}")
    return {
        "video_path": str(p),
        "subtitle_path": None,
        "info": {"title": p.name, "url": str(p)},
        "work_dir": str(p.parent),
    }


def download(source: str, out_dir: Path, audio_only: bool = False, **kwargs) -> dict:
    if is_url(source):
        return download_media(source, out_dir, audio_only=audio_only, **kwargs)
    return resolve_local(source)


if __name__ == "__main__":
    configure_stdio()
    if len(sys.argv) != 3:
        raise SystemExit("usage: download.py <url-or-path> <out-dir>")
    print(json.dumps(download(sys.argv[1], Path(sys.argv[2])), indent=2))
