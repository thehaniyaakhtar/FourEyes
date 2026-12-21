"""Cheap static checks run before any AI call: syntax + ruff lint findings."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Finding:
    line: int
    code: str
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: [{self.code}] {self.message}"


def syntax_error(source: str) -> Finding | None:
    try:
        ast.parse(source)
        return None
    except SyntaxError as exc:
        return Finding(exc.lineno or 0, "E999", exc.msg)


# F = pyflakes (undefined names, unused vars), B = bugbear (likely bugs),
# E711/E712 = comparisons to None/True, PLW = pylint warnings.
RUFF_RULES = "F,B,E711,E712,E721,PLW"


def lint(source: str) -> list[Finding]:
    err = syntax_error(source)
    if err:
        return [err]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "solution.py"
        path.write_text(source)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "ruff", "check", "--isolated", "--select", RUFF_RULES,
                 "--output-format", "json", "--no-cache", str(path)],
                capture_output=True, text=True, timeout=20,
                env={"PATH": os.environ.get("PATH", "")},
            )
            items = json.loads(proc.stdout or "[]")
        except (subprocess.SubprocessError, json.JSONDecodeError, FileNotFoundError):
            return []
    return [Finding(i["location"]["row"], i["code"] or "?", i["message"]) for i in items]
