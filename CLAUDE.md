# video-watch

A skill that gives Claude video input. `/video` downloads a video, extracts timestamped frames and captions, and prints a report Claude can read.

## Structure

- `skills/video/SKILL.md` — skill contract the model reads when `/video` fires.
- `skills/video/scripts/` — Python scripts: `watch.py` (entry), `download.py`, `frames.py`, `transcript.py`, `runtime.py`.
- `.claude-plugin/` — Claude Code plugin manifest.
- `.codex-plugin/` — Codex/agents manifest.

## Requirements

Python 3.10+, ffmpeg, ffprobe, yt-dlp.

## Install

**Claude Code CLI:**
```
/plugin marketplace add <repo-url>
/plugin install video@video-watch
```

**claude.ai web:**
Upload `dist/video.skill` (built by `bash skills/video/scripts/build-skill.sh`).

## Usage

```
/video <url-or-path> [--detail balanced] [--start 1:00 --end 2:00] [--question "what happens?"]
```
