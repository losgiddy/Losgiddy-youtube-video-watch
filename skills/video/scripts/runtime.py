"""Cross-platform subprocess and stream helpers. Pure stdlib."""
from __future__ import annotations

import subprocess
import sys


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="backslashreplace")
            except (OSError, ValueError):
                pass


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace", **kwargs
        )
    except subprocess.TimeoutExpired as exc:
        stderr = (exc.stderr or b"").decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else str(exc.stderr or "")
        raise SystemExit(f"{cmd[0]} timed out: {stderr.strip()[-2000:]}") from None
    except OSError as exc:
        raise SystemExit(
            f"Cannot run {cmd[0]} ({type(exc).__name__}). "
            "Is it installed and on PATH?"
        ) from None


def diagnostic(text: str, limit: int = 2000) -> str:
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    return str(text or "").strip()[-limit:]
