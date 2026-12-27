"""Extract frames from video using ffmpeg. Pure stdlib."""
from __future__ import annotations

import json
import math
import os
import struct
import sys
from pathlib import Path

from runtime import configure_stdio, run

MAX_FPS = 2.0


def get_metadata(video_path: str) -> dict:
    """Probe video for duration, dimensions, codec, and stream info."""
    result = run([
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", str(Path(video_path).resolve()),
    ])
    if result.returncode != 0:
        raise SystemExit(f"ffprobe failed: {result.stderr.strip()[:500]}")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise SystemExit("ffprobe returned invalid JSON")

    duration = float(data.get("format", {}).get("duration", 0))
    video_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)

    width = int(video_stream["width"]) if video_stream and video_stream.get("width") else None
    height = int(video_stream["height"]) if video_stream and video_stream.get("height") else None
    codec = video_stream.get("codec_name") if video_stream else None

    return {
        "duration_seconds": duration if math.isfinite(duration) and duration > 0 else 0.0,
        "width": width,
        "height": height,
        "codec": codec,
        "has_video": video_stream is not None,
        "has_audio": audio_stream is not None,
    }


def auto_fps(duration: float, max_frames: int = 100) -> tuple[float, int]:
    """Pick an FPS that hits ~max_frames over the duration."""
    if duration <= 0:
        return 1.0, 1
    fps = min(max_frames / duration, MAX_FPS)
    fps = max(fps, 0.05)
    target = max(1, int(round(fps * duration)))
    return fps, min(target, max_frames)


def format_time(seconds: float) -> str:
    if seconds is None or not math.isfinite(seconds):
        return "??:??"
    s = max(0, int(seconds))
    h, remainder = divmod(s, 3600)
    m, sec = divmod(remainder, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def parse_time(value: str | None) -> float | None:
    if not value:
        return None
    parts = value.strip().split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        raise SystemExit(f"Invalid time format: {value}")
    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    raise SystemExit(f"Invalid time format: {value}")


def _mean_rgb(path: Path) -> tuple[int, int, int] | None:
    """Read a raw RGB frame dumped at 16x16 and return its mean color."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 16 * 16 * 3:
        return None
    pixels = 16 * 16
    r = sum(data[i] for i in range(0, pixels * 3, 3)) // pixels
    g = sum(data[i] for i in range(1, pixels * 3, 3)) // pixels
    b = sum(data[i] for i in range(2, pixels * 3, 3)) // pixels
    return (r, g, b)


def _color_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def extract_uniform(
    video_path: str,
    out_dir: Path,
    *,
    fps: float = 1.0,
    resolution: int = 512,
    max_frames: int | None = 100,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    dedup: bool = True,
) -> tuple[list[dict], dict]:
    """Extract frames at a uniform rate using ffmpeg."""
    out_dir.mkdir(parents=True, exist_ok=True)
    video = Path(video_path).resolve()

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    if start_seconds is not None:
        cmd += ["-ss", f"{start_seconds:.3f}"]
    cmd += ["-i", str(video)]
    if end_seconds is not None:
        duration = end_seconds - (start_seconds or 0)
        cmd += ["-t", f"{duration:.3f}"]

    cmd += [
        "-vf", f"fps={fps},scale={resolution}:-2:flags=lanczos",
        "-q:v", "2",
        str(out_dir / "frame_%05d.jpg"),
    ]
    result = run(cmd)
    if result.returncode != 0:
        raise SystemExit(f"ffmpeg frame extraction failed: {result.stderr.strip()[:500]}")

    offset = start_seconds or 0.0
    frame_files = sorted(out_dir.glob("frame_*.jpg"))
    frames = []
    for i, path in enumerate(frame_files):
        ts = offset + i / fps
        frames.append({"path": str(path), "timestamp_seconds": round(ts, 2), "reason": "uniform"})

    # Dedup: drop frames whose 16x16 mean color is very close to the previous
    if dedup and len(frames) > 2:
        thumb_dir = out_dir / "_thumbs"
        thumb_dir.mkdir(exist_ok=True)
        # Generate tiny thumbnails for comparison
        for f in frames:
            src = Path(f["path"])
            thumb = thumb_dir / (src.stem + ".rgb")
            run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(src), "-vf", "scale=16:16", "-pix_fmt", "rgb24",
                "-f", "rawvideo", str(thumb),
            ])
            f["_thumb"] = thumb

        kept = [frames[0]]
        prev_color = _mean_rgb(frames[0].get("_thumb", Path()))
        deduped = 0
        for f in frames[1:]:
            color = _mean_rgb(f.get("_thumb", Path()))
            if prev_color and color and _color_distance(prev_color, color) < 12:
                deduped += 1
                Path(f["path"]).unlink(missing_ok=True)
                continue
            kept.append(f)
            prev_color = color
        frames = kept

        # Clean up thumbs
        for f in frames:
            f.pop("_thumb", None)
        try:
            import shutil
            shutil.rmtree(thumb_dir, ignore_errors=True)
        except Exception:
            pass
    else:
        deduped = 0

    if max_frames and len(frames) > max_frames:
        step = len(frames) / max_frames
        frames = [frames[int(i * step)] for i in range(max_frames)]

    meta = {
        "engine": "uniform",
        "candidate_count": len(frame_files),
        "selected_count": len(frames),
        "deduped_count": deduped,
    }
    return frames, meta


def extract_at_timestamps(
    video_path: str,
    out_dir: Path,
    timestamps: list[float],
    *,
    resolution: int = 512,
) -> list[dict]:
    """Extract specific frames at given timestamps."""
    out_dir.mkdir(parents=True, exist_ok=True)
    video = Path(video_path).resolve()
    frames = []

    for i, ts in enumerate(sorted(timestamps)):
        out_path = out_dir / f"cue_{i:03d}_{int(ts)}s.jpg"
        result = run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{ts:.3f}", "-i", str(video),
            "-vf", f"scale={resolution}:-2:flags=lanczos",
            "-frames:v", "1", "-q:v", "2", str(out_path),
        ])
        if result.returncode == 0 and out_path.is_file():
            frames.append({
                "path": str(out_path),
                "timestamp_seconds": round(ts, 2),
                "reason": "cue",
            })
    return frames


if __name__ == "__main__":
    configure_stdio()
    if len(sys.argv) < 3:
        raise SystemExit("usage: frames.py <video-path> <out-dir> [--fps N] [--max N]")
    frames, meta = extract_uniform(sys.argv[1], Path(sys.argv[2]))
    print(json.dumps({"meta": meta, "frames": frames}, indent=2))
