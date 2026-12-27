"""Parse VTT captions and format transcripts. Pure stdlib."""
from __future__ import annotations

import re
import sys

from runtime import configure_stdio


def parse_vtt(path: str) -> list[dict]:
    """Parse a WebVTT file into [{start, end, text}, ...]."""
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError as exc:
        raise SystemExit(f"Cannot read caption file: {exc}") from None

    segments = []
    # Match timestamp lines: 00:00:01.234 --> 00:00:05.678
    pattern = re.compile(
        r"(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})"
    )
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        match = pattern.match(lines[i].strip())
        if match:
            start = _parse_ts(match.group(1), match.group(2), match.group(3), match.group(4))
            end = _parse_ts(match.group(5), match.group(6), match.group(7), match.group(8))
            i += 1
            caption_lines = []
            while i < len(lines) and lines[i].strip():
                caption_lines.append(lines[i].strip())
                i += 1
            text_clean = _clean_caption(" ".join(caption_lines))
            if text_clean:
                # Merge with previous if same text (yt-dlp duplicates)
                if segments and segments[-1]["text"] == text_clean:
                    segments[-1]["end"] = end
                else:
                    segments.append({"start": start, "end": end, "text": text_clean})
        i += 1
    return segments


def _parse_ts(hours: str | None, minutes: str, seconds: str, millis: str) -> float:
    h = int(hours.rstrip(":")) if hours else 0
    return h * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000


def _clean_caption(text: str) -> str:
    """Strip VTT tags and normalize whitespace."""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def filter_range(
    segments: list[dict],
    start: float | None = None,
    end: float | None = None,
) -> list[dict]:
    """Keep only segments overlapping [start, end]."""
    if start is None and end is None:
        return segments
    result = []
    for seg in segments:
        if start is not None and seg["end"] < start:
            continue
        if end is not None and seg["start"] > end:
            continue
        result.append(seg)
    return result


def format_transcript(segments: list[dict]) -> str:
    """Format segments as a readable timestamped transcript."""
    if not segments:
        return ""
    lines = []
    for seg in segments:
        ts = _fmt_time(seg["start"])
        lines.append(f"[{ts}] {seg['text']}")
    return "\n".join(lines)


def _fmt_time(seconds: float) -> str:
    s = max(0, int(seconds))
    h, remainder = divmod(s, 3600)
    m, sec = divmod(remainder, 60)
    if h:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"


if __name__ == "__main__":
    configure_stdio()
    if len(sys.argv) != 2:
        raise SystemExit("usage: transcript.py <vtt-file>")
    segments = parse_vtt(sys.argv[1])
    print(format_transcript(segments))
