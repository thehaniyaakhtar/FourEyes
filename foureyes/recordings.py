"""Recorded runs: real model replies saved once, replayed later.

A replayed run still downloads the repo, runs the tests, ranks lines and verifies the patch
live. Only the model's replies come from the recording, and the app labels them as such.
Useful when the network, the provider or a rate limit lets you down mid-demo.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

RECORDINGS_DIR = Path(__file__).resolve().parent.parent / "recordings"


def slug(target: str) -> str:
    """'https://github.com/o/ledgerkit/tree/bug/fx' -> 'repo-ledgerkit-bug-fx'; 'vwap' -> 'case-vwap'."""
    m = re.match(r"https?://(?:www\.)?github\.com/[^/]+/([^/]+)(?:/tree/(.+?))?/?$", target.strip())
    if m:
        return "repo-" + re.sub(r"[^a-z0-9]+", "-", f"{m[1]}-{m[2] or 'main'}".lower()).strip("-")
    return "case-" + re.sub(r"[^a-z0-9]+", "-", target.lower()).strip("-")


def path_for(target: str) -> Path:
    return RECORDINGS_DIR / f"{slug(target)}.json"


def save(target: str, model_name: str, replies: list[str], fixed: bool, path: Path | None = None) -> Path:
    out = path or path_for(target)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "target": target, "model": model_name, "fixed": fixed,
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "replies": replies,
    }, indent=1))
    return out


def available(target: str) -> dict | None:
    p = path_for(target)
    if not p.exists():
        return None
    data = json.loads(p.read_text())
    return {"path": str(p), "model": data.get("model", "?"), "recorded_at": data.get("recorded_at", "")[:10]}
