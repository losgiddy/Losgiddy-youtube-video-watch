# video-watch

A Claude Code skill that gives Claude video input. `/video` downloads a video, extracts timestamped frames and native captions, and prints a structured report Claude can read and reason over.

## Features

- Downloads video from YouTube (or any yt-dlp-supported site) or uses local files
- Extracts timestamped frames with ffmpeg, auto-scaled FPS
- Smart deduplication drops near-identical frames (16×16 RGB mean comparison)
- Pulls native captions (VTT) with language preference
- 4 detail levels: `transcript`, `efficient`, `balanced`, `detailed`
- Time range focus with `--start`/`--end`
- Pure stdlib Python — no pip dependencies for the core scripts

## Requirements

- Python 3.10+
- ffmpeg & ffprobe
- yt-dlp

## Install

**Claude Code CLI:**
```bash
/plugin marketplace add https://github.com/losgiddy/Losgiddy-youtube-video-watch
/plugin install video@video-watch
```

**claude.ai web:**

Upload `dist/video.skill` as a skill at claude.ai.

## Usage

```
/video <url-or-path>
/video <url> --detail detailed --question "What happens in this video?"
/video <url> --start 1:00 --end 3:00 --question "What is shown here?"
/video <local-file.mp4> --timestamps 0:30,1:15,2:00
```

### Options

| Option | Default | Description |
|---|---|---|
| `--detail` | `balanced` | Frame density: `transcript` (none), `efficient` (50), `balanced` (100), `detailed` (200) |
| `--start` / `--end` | full video | Focus on a time range (SS, MM:SS, HH:MM:SS) |
| `--timestamps` | — | Grab specific frames at these timestamps |
| `--max-frames` | per detail | Override frame cap |
| `--resolution` | 512 | Frame width in px (raise to 1024 for text-heavy content) |
| `--question` | — | Question about the video (passed as context) |
| `--no-dedup` | off | Keep near-duplicate frames |

## How it works

1. **Download** — yt-dlp fetches the video and native captions
2. **Frames** — ffmpeg extracts frames at auto-calculated FPS, then dedup drops near-identical ones
3. **Transcript** — VTT captions are parsed into timestamped segments
4. **Report** — A structured markdown report lists frame paths and transcript for Claude to read

## License

MIT
