"""The debugging agent: gather evidence -> hypothesize + patch -> verify -> retry.

`debug()` is a generator that yields progress events, so the web UI can show
each step live, and returns a final `DebugReport` (via StopIteration.value).
Use `run_debug()` if you only want the report.
"""

from __future__ import annotations

import difflib
import re
import time
from dataclasses import dataclass, field
from typing import Any, Generator

from . import prompts
from .guardrails import Flag, check_patch
from .llm import ChatModel
from .localize import LineScore, rank_lines
from .sandbox import RunResult, run_tests
from .static import lint


@dataclass
class AgentConfig:
    use_test_output: bool = True   # show the model real pytest failures
    use_lint: bool = True          # show ruff findings
    use_sbfl: bool = True          # show statistically suspicious lines
    max_attempts: int = 3          # >1 enables verify-and-retry
    top_k_lines: int = 5

    @classmethod
    def preset(cls, name: str) -> "AgentConfig":
        """Named configurations used by the benchmark ablation."""
        return {
            # How most people use a chatbot: paste code + tests, take the answer.
            "naive": cls(use_test_output=False, use_lint=False, use_sbfl=False, max_attempts=1),
            # Give the model tool evidence, but trust its first answer.
            "evidence": cls(max_attempts=1),
            # Full FourEyes: evidence + verify each patch + retry with feedback.
            "foureyes": cls(max_attempts=3),
        }[name]


@dataclass
class Attempt:
    number: int
    hypothesis: str
    buggy_lines: list[int]
    explanation: str
    patched_source: str
    diff: str
    verification: RunResult | None
    seconds: float
    flags: list[Flag] = field(default_factory=list)
    answered_by: str = ""  # the model that actually replied (differs from the first choice after a fallback)

    @property
    def accepted(self) -> bool:
        tests_ok = self.verification is not None and self.verification.all_passed
        return tests_ok and not any(f.blocking for f in self.flags)


@dataclass
class DebugReport:
    fixed: bool
    original_source: str
    final_source: str | None
    initial_run: RunResult
    ranking: list[LineScore] = field(default_factory=list)
    lint_findings: list[str] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)
    model_name: str = ""
    note: str = ""

    @property
    def final_attempt(self) -> Attempt | None:
        return self.attempts[-1] if self.attempts else None


# ---------------------------------------------------------------- parsing --

_CODE_RE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL)


def parse_reply(reply: str) -> dict[str, Any]:
    """Pull the structured fields out of the model's reply. Tolerant by design."""

    def field_(name: str) -> str:
        m = re.search(rf"{name}\s*:\s*(.+?)(?=\n[A-Z_]+\s*:|\n```|\Z)", reply, re.DOTALL)
        return m.group(1).strip() if m else ""

    blocks = _CODE_RE.findall(reply)
    code = max(blocks, key=len) if blocks else ""  # the full file is the longest block
    lines = [int(n) for n in re.findall(r"\d+", field_("BUGGY_LINES"))]
    return {
        "hypothesis": field_("HYPOTHESIS") or "(no hypothesis given)",
        "buggy_lines": lines,
        "explanation": field_("EXPLANATION"),
        "code": code.rstrip() + "\n" if code else "",
    }


def make_diff(before: str, after: str) -> str:
    return "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile="solution.py (before)", tofile="solution.py (after)",
        )
    )


def changed_lines(before: str, after: str) -> list[int]:
    """Line numbers in `before` that the patch touched (for localization scoring)."""
    out: list[int] = []
    sm = difflib.SequenceMatcher(a=before.splitlines(), b=after.splitlines())
    for tag, i1, i2, _j1, _j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            out.extend(range(i1 + 1, i2 + 1))
        elif tag == "insert":
            out.append(max(i1, 1))
    return out


# ------------------------------------------------------------------ agent --


def debug(
    source: str, tests: str, model: ChatModel, config: AgentConfig | None = None
) -> Generator[dict[str, Any], None, DebugReport]:
    cfg = config or AgentConfig()
    src_lines = source.splitlines()

    # Step 1: run the tests on the original code.
    yield {"type": "step", "text": "Running your tests on the original code"}
    initial = run_tests(source, tests, with_coverage=cfg.use_sbfl)
    yield {"type": "initial_run", "run": initial}
    report = DebugReport(False, source, None, initial, model_name=model.name)

    if initial.all_passed:
        report.fixed, report.final_source = True, source
        report.note = "All tests already pass. Nothing to fix (or the tests do not catch the bug)."
        yield {"type": "done", "report": report}
        return report

    # Step 2: static analysis.
    if cfg.use_lint:
        yield {"type": "step", "text": "Running static analysis (ruff)"}
        report.lint_findings = [str(f) for f in lint(source)]
        yield {"type": "lint", "findings": report.lint_findings}

    # Step 3: statistical fault localization.
    suspicious = None
    if cfg.use_sbfl and initial.coverage and initial.failed:
        yield {"type": "step", "text": "Ranking suspicious lines from test coverage (Ochiai SBFL)"}
        report.ranking = rank_lines(initial.coverage, initial.passed, initial.failed)
        suspicious = [
            (s.line, s.score, src_lines[s.line - 1] if s.line <= len(src_lines) else "")
            for s in report.ranking[: cfg.top_k_lines] if s.score > 0
        ]
        yield {"type": "ranking", "ranking": report.ranking}

    # Step 4..n: hypothesize + patch, then verify, retry with feedback.
    previous: list[dict] = []
    for n in range(1, cfg.max_attempts + 1):
        yield {"type": "step", "text": f"Attempt {n}: asking the model for a root cause and a patch"}
        user = prompts.build_user_prompt(
            source, tests,
            initial.output if cfg.use_test_output else None,
            report.lint_findings if cfg.use_lint else None,
            suspicious, previous,
        )
        t0 = time.time()
        try:
            reply = model.chat(prompts.SYSTEM, user)
        except Exception as exc:  # network, rate limit, bad key...
            report.note = f"Model call failed: {type(exc).__name__}: {exc}"
            yield {"type": "error", "text": report.note}
            break
        parsed = parse_reply(reply)
        patched = parsed["code"]

        flags: list[Flag] = []
        if not patched.strip():
            verification, diff = None, ""
            summary, output = "model returned no code block", ""
        else:
            diff = make_diff(source, patched)
            yield {"type": "step", "text": f"Attempt {n}: verifying the patch by re-running the tests"}
            verification = run_tests(patched, tests, with_coverage=False)
            summary, output = verification.summary(), verification.output
            flags = check_patch(source, patched, tests, len(changed_lines(source, patched)))
            blocking = [f for f in flags if f.blocking]
            if blocking and verification.all_passed:
                summary = "tests pass but the patch was REJECTED by guardrails"
                output = "\n".join(str(f) for f in blocking) + (
                    "\nFix the root cause generally; do not hard-code expected outputs "
                    "or change function signatures.")

        attempt = Attempt(
            n, parsed["hypothesis"], parsed["buggy_lines"], parsed["explanation"],
            patched, diff, verification, time.time() - t0, flags, model.name,
        )
        report.attempts.append(attempt)
        yield {"type": "attempt", "attempt": attempt}

        if attempt.accepted:
            report.fixed, report.final_source = True, patched
            break
        previous.append({"hypothesis": parsed["hypothesis"], "diff": diff or "(none)",
                         "summary": summary, "output": output})

    if not report.fixed and not report.note:
        report.note = f"No verified fix after {len(report.attempts)} attempt(s)."
    report.model_name = model.name
    yield {"type": "done", "report": report}
    return report


def run_debug(source: str, tests: str, model: ChatModel, config: AgentConfig | None = None) -> DebugReport:
    gen = debug(source, tests, model, config)
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value
