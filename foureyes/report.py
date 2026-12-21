"""Audit trail for a debugging run.

In regulated environments an automated code change needs a record of what
was changed, why, on what evidence, by which model, and how it was verified.
Every FourEyes run can be exported as Markdown (for humans) or JSON (for tools).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from . import __version__
from .agent import AgentConfig, DebugReport


def run_id(source: str, tests: str) -> str:
    return hashlib.sha256((source + "\0" + tests).encode()).hexdigest()[:12]


def _decision(r: DebugReport) -> str:
    if r.fixed and not r.attempts:
        return "NO CHANGE: tests already pass"
    if r.fixed:
        warn = r.final_attempt.flags if r.final_attempt else []
        return "PROPOSED FIX, VERIFIED" + (" (non-blocking flags: review)" if warn else "") + \
            ". Requires human approval before merge."
    return "NO VERIFIED FIX. Escalate to a developer."


def to_dict(r: DebugReport, tests: str, config: AgentConfig) -> dict:
    return {
        "tool": f"foureyes {__version__}",
        "run_id": run_id(r.original_source, tests),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": r.model_name,
        "config": vars(config),
        "decision": _decision(r),
        "initial": {"summary": r.initial_run.summary() if r.initial_run else "not run",
                    "failing_tests": r.initial_run.failed if r.initial_run else []},
        "evidence": {
            "lint": r.lint_findings,
            "top_suspicious_lines": [
                {"line": f"{s.file}:{s.line}" if hasattr(s, "file") else s.line,
                 "ochiai": round(s.score, 3), "failing_hits": s.ef, "passing_hits": s.ep}
                for s in r.ranking[:5]
            ],
        },
        "attempts": [
            {
                "n": a.number,
                "hypothesis": a.hypothesis,
                "suspected_lines": a.buggy_lines,
                "explanation": a.explanation,
                "diff": a.diff,
                "verification": a.verification.summary() if a.verification else "no code returned",
                "guardrail_flags": [str(f) for f in a.flags],
                "accepted": a.accepted,
                "answered_by": a.answered_by,
                "seconds": round(a.seconds, 2),
            }
            for a in r.attempts
        ],
        "note": r.note,
    }


def to_markdown(r: DebugReport, tests: str, config: AgentConfig) -> str:
    d = to_dict(r, tests, config)
    lines = [
        f"# FourEyes audit report `{d['run_id']}`",
        "",
        "| Field | Value |", "|---|---|",
        f"| Decision | **{d['decision']}** |",
        f"| Time (UTC) | {d['timestamp_utc']} |",
        f"| Model | `{d['model']}` |",
        f"| Tool | {d['tool']} |",
        f"| Initial state | {d['initial']['summary']} |",
        f"| Failing tests | {', '.join(d['initial']['failing_tests']) or '-'} |",
        "",
        "## Evidence collected before any AI call",
        "",
        "**Static analysis:** " + ("; ".join(d["evidence"]["lint"]) or "no findings"),
        "",
    ]
    if d["evidence"]["top_suspicious_lines"]:
        lines += ["**Most suspicious lines (Ochiai):**", "",
                  "| Line | Score | Failing tests hit | Passing tests hit |", "|---|---|---|---|"]
        lines += [f"| {s['line']} | {s['ochiai']} | {s['failing_hits']} | {s['passing_hits']} |"
                  for s in d["evidence"]["top_suspicious_lines"]]
        lines.append("")
    for a in d["attempts"]:
        lines += [
            f"## Attempt {a['n']}: {'ACCEPTED' if a['accepted'] else 'REJECTED'}",
            "",
            f"- **Model:** `{a['answered_by'] or d['model']}`",
            f"- **Hypothesis:** {a['hypothesis']}",
            f"- **Suspected lines:** {a['suspected_lines'] or '-'}",
            f"- **Verification:** {a['verification']}",
            f"- **Guardrails:** {'; '.join(a['guardrail_flags']) or 'all clear'}",
            "",
            f"{a['explanation']}",
            "",
            "```diff", a["diff"].rstrip() or "(no diff)", "```", "",
        ]
    if d["note"]:
        lines += [f"> {d['note']}", ""]
    return "\n".join(lines)


def to_json(r: DebugReport, tests: str, config: AgentConfig) -> str:
    return json.dumps(to_dict(r, tests, config), indent=2)
