#!/usr/bin/env python3
"""/video entry point: download, extract frames, parse transcript, print report.

Claude reads each frame path with its Read tool to see the video.
"""
from __future__ import annotations

import argparse
import math
import shutil
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(SCRIPT_DIR))

from runtime import configure_stdio
from download import download, fetch_captions, is_url
from frames import (
    auto_fps, extract_at_timestamps, extract_uniform,
    format_time, get_metadata, parse_time,
)
from transcript import filter_range, format_transcript, parse_vtt


DETAIL_CAPS = {
    "transcript": None,
    "efficient": 50,
    "balanced": 100,
    "detailed": 200,
}


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="video",
        description="Download a video, extract frames, surface the transcript.",
    )
    ap.add_argument("source", help="Video URL or local file path")
    ap.add_argument("--detail", choices=list(DETAIL_CAPS), default="balanced",
                    help="Frame density: transcript (none), efficient (50), balanced (100), detailed (200)")
    ap.add_argument("--max-frames", type=int, default=None, help="Override frame cap")
    ap.add_argument("--resolution", type=int, default=512, help="Frame width in px (default 512)")
    ap.add_argument("--fps", type=float, default=None, help="Override auto-fps (max 2.0)")
    ap.add_argument("--start", type=str, default=None, help="Focus start (SS, MM:SS, HH:MM:SS)")
    ap.add_argument("--end", type=str, default=None, help="Focus end (SS, MM:SS, HH:MM:SS)")
    ap.add_argument("--timestamps", type=str, default=None,
                    help="Comma-separated timestamps to grab specific frames at")
    ap.add_argument("--no-dedup", action="store_true", help="Keep near-duplicate frames")
    ap.add_argument("--out-dir", type=str, default=None, help="Parent for work directory")
    ap.add_argument("--question", type=str, default=None, help="Question about the video (for context)")
    args = ap.parse_args()

    max_frames = args.max_frames if args.max_frames is not None else DETAIL_CAPS.get(args.detail, 100)
    start_sec = parse_time(args.start)
    end_sec = parse_time(args.end)

    # Validate
    if args.resolution < 64 or args.resolution > 2048:
        ap.error("--resolution must be 64..2048")
    if args.fps is not None and (args.fps <= 0 or args.fps > 2.0):
        ap.error("--fps must be 0 < fps <= 2.0")
    if max_frames is not None and max_frames < 1:
        ap.error("--max-frames must be >= 1")

    cue_timestamps = []
    if args.timestamps:
        for t in args.timestamps.split(","):
            parsed = parse_time(t.strip())
            if parsed is not None:
                cue_timestamps.append(parsed)

    parent = Path(args.out_dir).expanduser().resolve() if args.out_dir else None
    if parent:
        parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="video-", dir=parent))
    print(f"[video] work dir: {work}", file=sys.stderr)

    url_source = is_url(args.source)
    errors = []
    all_segments = []
    transcript_source = None
    video_path = None
    visual_error = None

    # --- Captions ---
    dl = {"subtitle_path": None, "info": {}}
    if url_source:
        print("[video] fetching metadata and captions…", file=sys.stderr)
        dl = fetch_captions(args.source, work / "download")
        errors.extend(dl.get("errors", []))
        if dl.get("subtitle_path"):
            try:
                all_segments = parse_vtt(dl["subtitle_path"])
                track = dl.get("caption_track") or {}
                transcript_source = f"captions ({track.get('language', 'unknown')}, {track.get('kind', 'unknown')})"
            except (OSError, ValueError) as exc:
                errors.append(f"Caption parsing failed: {exc}")

    # --- Media download ---
    audio_only = args.detail == "transcript" and not cue_timestamps
    need_media = not (audio_only and bool(all_segments) and url_source)
    if need_media:
        try:
            print("[video] downloading media…" if url_source else "[video] using local file…", file=sys.stderr)
            media = download(
                args.source, work / "download",
                audio_only=audio_only,
                **({"context": dl} if url_source else {}),
            )
            dl.update(media)
            video_path = dl.get("video_path")
        except SystemExit as exc:
            visual_error = f"Media unavailable: {exc}"
            errors.append(visual_error)

    # --- Metadata ---
    meta = {"duration_seconds": 0.0, "width": None, "height": None, "has_video": False, "has_audio": False}
    try:
        dur = float((dl.get("info") or {}).get("duration") or 0)
        if math.isfinite(dur) and dur > 0:
            meta["duration_seconds"] = dur
    except (TypeError, ValueError):
        pass
    if video_path:
        try:
            meta = get_metadata(video_path)
        except SystemExit as exc:
            visual_error = f"Metadata unavailable: {exc}"
            errors.append(visual_error)

    full_duration = meta["duration_seconds"]
    effective_start = start_sec or 0.0
    effective_end = min(end_sec, full_duration) if end_sec is not None and full_duration > 0 else (end_sec or full_duration)
    effective_duration = max(0.0, effective_end - effective_start)
    focused = start_sec is not None or end_sec is not None

    # --- Frame extraction ---
    frames = []
    frame_meta = {"engine": "none", "candidate_count": 0, "selected_count": 0, "deduped_count": 0}

    if video_path and meta.get("has_video") and args.detail != "transcript":
        fps_val, target = auto_fps(effective_duration, max_frames=max_frames or 100)
        if args.fps is not None:
            fps_val = min(args.fps, 2.0)

        try:
            print(f"[video] extracting frames (detail={args.detail}, fps={fps_val:.2f})…", file=sys.stderr)
            frames, frame_meta = extract_uniform(
                video_path, work / "frames",
                fps=fps_val,
                resolution=args.resolution,
                max_frames=max_frames,
                start_seconds=start_sec,
                end_seconds=effective_end if focused else None,
                dedup=not args.no_dedup,
            )
        except SystemExit as exc:
            visual_error = f"Frame extraction failed: {exc}"
            errors.append(visual_error)

    # Cue frames
    cue_frames = []
    if video_path and meta.get("has_video") and cue_timestamps:
        try:
            cue_frames = extract_at_timestamps(
                video_path, work / "cue_frames", cue_timestamps, resolution=args.resolution,
            )
            frames = frames + cue_frames
        except SystemExit as exc:
            errors.append(f"Cue frame extraction failed: {exc}")

    # --- Filter transcript to range ---
    transcript_segments = filter_range(all_segments, start_sec, end_sec) if focused else all_segments
    transcript_text = format_transcript(transcript_segments)

    for error in errors:
        print(f"[video] {error}", file=sys.stderr)

    # === Report ===
    info = dl.get("info") or {}
    print()
    print("# video: report")
    print()
    print(f"- **Source:** {args.source}")
    if video_path:
        print(f"- **Local media:** `{video_path}`")
    if visual_error:
        print(f"- **Visual status:** {visual_error}")
    if errors:
        label = "partial evidence" if frames or transcript_segments else "unavailable evidence"
        print(f"- **Result:** {label}")
    if info.get("title"):
        print(f"- **Title:** {info['title']}")
    if info.get("uploader"):
        print(f"- **Uploader:** {info['uploader']}")
    print(f"- **Duration:** {format_time(full_duration)} ({full_duration:.1f}s)")
    if focused:
        print(f"- **Focus:** {format_time(effective_start)} → {format_time(effective_end)} ({effective_duration:.1f}s)")
    if meta.get("width") and meta.get("height"):
        print(f"- **Resolution:** {meta['width']}x{meta['height']} ({meta.get('codec') or 'unknown'})")
    print(f"- **Detail:** {args.detail}")

    if args.detail != "transcript":
        cap_label = "unlimited" if max_frames is None else str(max_frames)
        deduped = frame_meta.get("deduped_count", 0)
        dedup_note = f", {deduped} duplicates dropped" if deduped else ""
        print(
            f"- **Frames:** {frame_meta['selected_count']} selected from "
            f"{frame_meta['candidate_count']} candidates (cap {cap_label}{dedup_note})"
        )
    else:
        print("- **Frames:** skipped (transcript detail)")

    if cue_frames:
        print(f"- **Cue frames:** {len(cue_frames)} at requested timestamps")

    if transcript_segments:
        in_range = " in range" if focused else ""
        print(f"- **Transcript:** {len(transcript_segments)} segments{in_range} (via {transcript_source or 'captions'})")
    else:
        status = "no captions available" if not all_segments else "no speech in range"
        print(f"- **Transcript:** {status}")

    if args.question:
        print(f"- **Question:** {args.question}")

    if full_duration > 600 and args.detail not in ("transcript", "detailed"):
        mins = int(full_duration // 60)
        print()
        print(
            f"> **Note:** {mins}-minute video. Frame coverage is sparse under `{args.detail}`. "
            "Use `--start/--end` to focus, or `--detail detailed` for more frames."
        )

    print()
    print("## Frames")
    print()
    if frames:
        print(f"Frames directory: `{work / 'frames'}`")
        print()
        print("**Read each frame path with the Read tool to view the image.**")
        print()
        for frame in frames:
            print(f"- `{frame['path']}` (t={format_time(frame['timestamp_seconds'])}, {frame.get('reason', 'selected')})")
    else:
        print("_No frames extracted._")

    print()
    print("## Transcript")
    print()
    if transcript_text:
        label = transcript_source or "captions"
        if focused:
            print(f"_Source: {label}. Range: {format_time(effective_start)} → {format_time(effective_end)}._")
        else:
            print(f"_Source: {label}._")
        print()
        print("```")
        print(transcript_text)
        print("```")
    else:
        print("_No transcript available._")

    if errors:
        print()
        print("## Errors")
        for error in errors:
            print(f"- {error}")

    print()
    print("---")
    print(f"_Work dir: `{work}` — delete when done._")

    return 1 if errors and not frames and not transcript_segments else 0


if __name__ == "__main__":
    configure_stdio()
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
