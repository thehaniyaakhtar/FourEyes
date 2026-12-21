"""Repository debugging agent: the same maker-checker loop as `agent.py`, across files.

Maker:   the LLM sees the failing tests, the statistically most suspicious lines across the
         whole repo, and the top suspicious source files; it returns full corrected files.
Checker: the patch is applied to a fresh copy and the ENTIRE test suite is re-run. Guardrails
         block edits to test files, edits to files the model wasn't shown, hard-coded test
         values and changed signatures.
Output:  a unified diff you can `git apply`, plus the usual audit report.
"""

from __future__ import annotations

import difflib
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generator

from .agent import Attempt, DebugReport
from .guardrails import Flag, check_patch
from .llm import ChatModel
from .prompts import numbered
from .repo import RepoError, RepoInfo, download, parse_url, rank_repo, run_suite, scan, top_files
from .static import lint

MAX_FILE_CHARS = 12_000   # per source file sent to the model
MAX_TEST_CHARS = 6_000    # per failing test file sent to the model

SYSTEM = """You are a careful senior Python engineer debugging a repository.
You get failing pytest output, statistically suspicious lines across the repo, and the most
suspicious source files. The failing test may be far from the root cause: follow the call chain.
Rules:
- Fix the ROOT CAUSE with the smallest change. Keep public function names and signatures.
- Never edit test files. Never hard-code values from the tests.
- Only edit files you were shown.

Reply in EXACTLY this format:
HYPOTHESIS: <one sentence: the root cause and why the failing tests fail>
BUGGY_LINES: <path:line, path:line>
EXPLANATION: <2-4 sentences a junior developer would understand>
Then, for EACH file you change:
FILE: <path exactly as shown>
```python
<the COMPLETE corrected file>
```"""


@dataclass
class RepoAttempt(Attempt):
    files: dict[str, str] = field(default_factory=dict)  # path -> new content


@dataclass
class RepoConfig:
    max_attempts: int = 3
    top_k_files: int = 3
    top_k_lines: int = 8


_FILE_RE = re.compile(r"FILE:\s*`?([^\s`]+)`?\s*\n+```(?:python|py)?\s*\n(.*?)```", re.DOTALL)


def parse_reply(reply: str) -> dict[str, Any]:
    def field_(name: str) -> str:
        m = re.search(rf"{name}\s*:\s*(.+?)(?=\n[A-Z_]+\s*:|\n```|\Z)", reply, re.DOTALL)
        return m.group(1).strip() if m else ""

    lines = re.findall(r"([\w./-]+\.py):(\d+)", field_("BUGGY_LINES"))
    files = {path.strip(): code.rstrip() + "\n" for path, code in _FILE_RE.findall(reply)}
    return {
        "hypothesis": field_("HYPOTHESIS") or "(no hypothesis given)",
        "buggy_lines": [f"{p}:{n}" for p, n in lines],
        "explanation": field_("EXPLANATION"),
        "files": files,
    }


def make_patch(root: Path, files: dict[str, str]) -> str:
    out = []
    for path, new in sorted(files.items()):
        old_path = root / path
        old = old_path.read_text() if old_path.exists() else ""
        out.extend(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                        fromfile=f"a/{path}", tofile=f"b/{path}"))
    return "".join(out)


def build_prompt(info: RepoInfo, output: str, failed: list[str], suspicious, files: list[str],
                 lint_findings: list[str], previous: list[dict]) -> str:
    root = info.root
    parts = [f"## Failing tests ({len(failed)})\n" + "\n".join(f"- {t}" for t in failed[:20]),
             "## pytest output\n```\n" + output.strip()[-3500:] + "\n```"]
    if suspicious:
        rows = []
        for s in suspicious:
            src = (root / s.file).read_text(errors="ignore").splitlines()
            code = src[s.line - 1].strip() if s.line <= len(src) else ""
            rows.append(f"- {s.file}:{s.line} (score {s.score:.2f}): `{code}`")
        parts.append("## Statistical fault localization (Ochiai) across the repo\n"
                     "Lines run mostly by FAILING tests rank highest. A hint, not proof.\n" + "\n".join(rows))
    if lint_findings:
        parts.append("## Static analysis (ruff)\n" + "\n".join(f"- {f}" for f in lint_findings[:15]))
    for f in files:
        text = (root / f).read_text(errors="ignore")[:MAX_FILE_CHARS]
        parts.append(f"## {f} (numbered)\n```\n{numbered(text)}\n```")
    failing_test_files = []
    for t in failed:
        mod = t.split(".")
        for tf in info.test_files:
            if Path(tf).stem in mod and tf not in failing_test_files:
                failing_test_files.append(tf)
    for tf in failing_test_files[:3]:
        parts.append(f"## {tf} (test file, read-only)\n```python\n"
                     f"{(root / tf).read_text(errors='ignore')[:MAX_TEST_CHARS]}\n```")
    for i, att in enumerate(previous, 1):
        parts.append(f"## PREVIOUS ATTEMPT {i} WAS REJECTED\nHypothesis: {att['hypothesis']}\n"
                     f"Patch:\n```diff\n{att['diff'][-2500:]}\n```\nResult: {att['summary']}\n"
                     f"```\n{att['output'][-1500:]}\n```\nReconsider the root cause; do not repeat this change.")
    parts.append("Now respond in the required format.")
    return "\n\n".join(parts)


def _guardrails(info: RepoInfo, shown: list[str], files: dict[str, str]) -> list[Flag]:
    flags: list[Flag] = []
    tests_text = "\n".join((info.root / t).read_text(errors="ignore") for t in info.test_files)
    for path, new in files.items():
        if path in info.test_files:
            flags.append(Flag("test-edited", True, f"patch modifies test file {path}"))
            continue
        if path not in shown:
            flags.append(Flag("unshown-file", True, f"patch edits {path}, which the model was not shown"))
            continue
        old = (info.root / path).read_text(errors="ignore")
        changed = sum(1 for line in difflib.ndiff(old.splitlines(), new.splitlines()) if line[:1] in "+-")
        for f in check_patch(old, new, tests_text, changed // 2):
            f.detail = f"{path}: {f.detail}"
            flags.append(f)
    return flags


def debug_repo(url_or_path: str, model: ChatModel, config: RepoConfig | None = None
               ) -> Generator[dict[str, Any], None, DebugReport]:
    cfg = config or RepoConfig()
    tmp = Path(tempfile.mkdtemp(prefix="foureyes_dl_"))
    report = DebugReport(False, url_or_path, None, None, model_name=model.name)  # type: ignore[arg-type]
    try:
        # 1. Fetch + scan
        local = Path(url_or_path)
        if local.is_dir():
            root = local
        else:
            spec = parse_url(url_or_path)
            yield {"type": "step", "text": f"Downloading {spec.label} from GitHub"}
            root = download(spec, tmp)
        info = scan(root)
        yield {"type": "repo", "info": info}

        # 2. Run the full suite with per-test coverage
        yield {"type": "step", "text": "Running the full test suite with per-test coverage"}
        initial, coverage = run_suite(root)
        report.initial_run = initial
        yield {"type": "initial_run", "run": initial}
        if initial.all_passed:
            report.fixed, report.note = True, "All tests already pass. Nothing to fix."
            yield {"type": "done", "report": report}
            return report
        if not initial.tests:
            raise RepoError("No tests ran. Check the pytest output for import or collection errors.")

        # 3. Localize across files
        yield {"type": "step", "text": "Ranking suspicious lines across the repository (Ochiai)"}
        ranking = rank_repo(coverage, initial.passed, initial.failed)
        report.ranking = ranking  # type: ignore[assignment]
        shown = top_files(ranking, cfg.top_k_files) or info.source_files[: cfg.top_k_files]
        yield {"type": "ranking", "ranking": ranking, "files": shown}

        # 4. Lint the files we will show
        report.lint_findings = [f"{f}: {x}" for f in shown for x in lint((root / f).read_text(errors="ignore"))]
        yield {"type": "lint", "findings": report.lint_findings}

        suspicious = [s for s in ranking if s.score > 0][: cfg.top_k_lines]
        previous: list[dict] = []
        for n in range(1, cfg.max_attempts + 1):
            yield {"type": "step", "text": f"Attempt {n}: asking {model.name} for a root cause and a patch"}
            prompt = build_prompt(info, initial.output, initial.failed, suspicious, shown,
                                  report.lint_findings, previous)
            t0 = time.time()
            try:
                reply = model.chat(SYSTEM, prompt)
            except Exception as exc:
                report.note = f"Model call failed: {type(exc).__name__}: {exc}"
                yield {"type": "error", "text": report.note}
                break
            parsed = parse_reply(reply)
            files = parsed["files"]
            patch = make_patch(root, files) if files else ""
            verification, flags = None, []
            summary, output = "model returned no FILE blocks", ""
            if files:
                flags = _guardrails(info, shown, files)
                blocking = [f for f in flags if f.blocking]
                if any(f.kind in ("test-edited", "unshown-file", "syntax-error") for f in blocking):
                    summary = "rejected by guardrails before running"
                    output = "\n".join(str(f) for f in blocking)
                else:
                    yield {"type": "step", "text": f"Attempt {n}: applying the patch and re-running the full suite"}
                    with tempfile.TemporaryDirectory(prefix="foureyes_patch_") as ptmp:
                        work = Path(ptmp) / "repo"
                        shutil.copytree(root, work)
                        for path, content in files.items():
                            (work / path).write_text(content)
                        verification, _ = run_suite(work, with_coverage=False)
                    summary, output = verification.summary(), verification.output
                    if blocking and verification.all_passed:
                        summary = "tests pass but the patch was REJECTED by guardrails"
                        output = "\n".join(str(f) for f in blocking) + \
                            "\nFix the root cause generally; no hard-coded test values or signature changes."
            attempt = RepoAttempt(n, parsed["hypothesis"], parsed["buggy_lines"], parsed["explanation"],
                                  patch, patch, verification, time.time() - t0, flags, files)
            report.attempts.append(attempt)
            yield {"type": "attempt", "attempt": attempt}
            if attempt.accepted:
                report.fixed, report.final_source = True, patch
                break
            previous.append({"hypothesis": parsed["hypothesis"], "diff": patch or "(none)",
                             "summary": summary, "output": output})
        if not report.fixed and not report.note:
            report.note = f"No verified fix after {len(report.attempts)} attempt(s)."
    except RepoError as exc:
        report.note = str(exc)
        yield {"type": "error", "text": str(exc)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    yield {"type": "done", "report": report}
    return report


def run_debug_repo(url_or_path: str, model: ChatModel, config: RepoConfig | None = None) -> DebugReport:
    gen = debug_repo(url_or_path, model, config)
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value
