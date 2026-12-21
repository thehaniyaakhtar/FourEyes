"""Repository debugging agent: the same maker-checker loop as `agent.py`, across files.

Maker:   the LLM sees the failing tests, the statistically most suspicious lines across the
         repo, the call chain around them, and the top suspicious files. It may investigate
         first with a small budget of tools (OPEN, SEARCH, CALLERS, RUN), then returns full
         corrected files.
Checker: the patch is applied to a fresh copy. The affected tests run first (fast rejection),
         then the ENTIRE suite. Guardrails block test edits, edits to files the model never
         saw, hard-coded test answers and changed signatures.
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

from . import codemap
from .agent import Attempt, DebugReport
from .guardrails import Flag, check_patch
from .llm import ChatModel
from .prompts import numbered
from .repo import (_IGNORE, RepoError, RepoInfo, download, parse_url, rank_repo, run_suite, scan, top_files)
from .static import lint

MAX_FILE_CHARS = 12_000   # per source file sent to the model
MAX_TEST_CHARS = 6_000    # per failing test file sent to the model
MAX_OBSERVATION = 3_000   # per tool result

SYSTEM = """You are a careful senior Python engineer debugging a repository.
You get failing pytest output, statistically suspicious lines across the repo, the call chain
around them, and the most suspicious source files. The failing test may be far from the root
cause: follow the call chain.
Rules:
- Fix the ROOT CAUSE with the smallest change. Keep public function names and signatures.
- Never edit test files. Never hard-code values from the tests.
- Only edit files you were shown or opened.
{tools}
When you are ready, reply in EXACTLY this format:
HYPOTHESIS: <one sentence: the root cause and why the failing tests fail>
BUGGY_LINES: <path:line, path:line>
EXPLANATION: <2-4 sentences a junior developer would understand>
Then, for EACH file you change:
FILE: <path exactly as shown>
```python
<the COMPLETE corrected file>
```"""

TOOLS = """
Before answering you MAY investigate, one action per reply, by replying with ONLY one line:
ACTION: OPEN <path>                 show a file you have not seen
ACTION: SEARCH <text>               find lines containing text across the repo
ACTION: CALLERS <function_name>     list functions that call it
ACTION: RUN <test node id>          run one test, e.g. tests/test_x.py::test_y
You have {n} actions. Investigate only if the evidence below is not enough."""


@dataclass
class RepoAttempt(Attempt):
    files: dict[str, str] = field(default_factory=dict)        # path -> new content
    actions: list[tuple[str, str]] = field(default_factory=list)  # (action, short observation)
    targeted: str = ""                                          # result of the affected-tests run


@dataclass
class RepoConfig:
    max_attempts: int = 3
    top_k_files: int = 3
    top_k_lines: int = 8
    explore_steps: int = 2        # tool actions per attempt; 0 = one-shot (each action re-sends the prompt)
    prompt_chars: int = 14_000    # ~3.5k tokens, so each call fits a free tier's per-minute budget
    install_deps: bool = False    # opt-in wheel installs
    allow_installed: bool = False  # CI mode: dependencies already installed by the caller
    targeted_first: bool = True   # run affected tests before the full suite


_FILE_RE = re.compile(r"FILE:\s*`?([^\s`]+)`?\s*\n+```(?:python|py)?\s*\n(.*?)```", re.DOTALL)
_ACTION_RE = re.compile(r"^\s*ACTION:\s*(OPEN|SEARCH|CALLERS|RUN)\s+(.+?)\s*$", re.MULTILINE)


def parse_reply(reply: str) -> dict[str, Any]:
    def field_(name: str) -> str:
        m = re.search(rf"{name}\s*:\s*(.+?)(?=\n[A-Z_]+\s*:|\n```|\Z)", reply, re.DOTALL)
        return m.group(1).strip() if m else ""

    lines = re.findall(r"([\w./-]+\.py):(\d+)", field_("BUGGY_LINES"))
    files = {path.strip(): code.rstrip() + "\n" for path, code in _FILE_RE.findall(reply)}
    action = _ACTION_RE.search(reply) if not files else None
    return {
        "hypothesis": field_("HYPOTHESIS") or "(no hypothesis given)",
        "buggy_lines": [f"{p}:{n}" for p, n in lines],
        "explanation": field_("EXPLANATION"),
        "files": files,
        "action": (action.group(1), action.group(2).strip().strip("`")) if action else None,
    }


def make_patch(root: Path, files: dict[str, str]) -> str:
    out = []
    for path, new in sorted(files.items()):
        old_path = root / path
        old = old_path.read_text() if old_path.exists() else ""
        out.extend(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                        fromfile=f"a/{path}", tofile=f"b/{path}"))
    return "".join(out)


# ------------------------------------------------------------------ tools --

class Toolbox:
    """The agent's read-only view of the repository (plus running single tests)."""

    def __init__(self, info: RepoInfo, cmap: codemap.CodeMap, nodeids: dict[str, str], extra_path: Path | None):
        self.info, self.cmap, self.nodeids, self.extra_path = info, cmap, nodeids, extra_path
        self.all_files = set(info.source_files) | set(info.test_files)
        self.opened: set[str] = set()

    def run(self, verb: str, arg: str) -> str:
        try:
            return getattr(self, f"_{verb.lower()}")(arg)[:MAX_OBSERVATION]
        except Exception as exc:  # a tool error is an observation, not a crash
            return f"error: {exc}"

    def _open(self, path: str) -> str:
        path = path.split()[0]
        if path not in self.all_files:
            close = difflib.get_close_matches(path, sorted(self.all_files), n=3)
            return f"no such Python file: {path}" + (f". Did you mean {', '.join(close)}?" if close else "")
        if path in self.info.source_files:
            self.opened.add(path)
        return f"{path}:\n" + numbered((self.info.root / path).read_text(errors="ignore")[:MAX_FILE_CHARS])

    def _search(self, text: str) -> str:
        hits = []
        for rel in sorted(self.all_files):
            for i, line in enumerate((self.info.root / rel).read_text(errors="ignore").splitlines(), 1):
                if text in line:
                    hits.append(f"{rel}:{i}: {line.strip()}")
                    if len(hits) == 25:
                        return "\n".join(hits) + "\n(more results truncated)"
        return "\n".join(hits) or f"no lines contain {text!r}"

    def _callers(self, name: str) -> str:
        name = name.split(".")[-1].strip("()")
        found = self.cmap.callers(name)
        return "\n".join(f"{f.file}:{f.start} {f.qualname}" for f in found[:25]) or f"nothing calls {name}()"

    def _run(self, nodeid: str) -> str:
        nodeid = self.nodeids.get(nodeid, nodeid)
        if not nodeid.split("::")[0] in self.info.test_files:
            return f"unknown test {nodeid!r}; use a node id like tests/test_x.py::test_y"
        result, _ = run_suite(self.info.root, with_coverage=False, select=[nodeid], extra_path=self.extra_path)
        return f"{result.summary()}\n{result.output[-2000:]}"


# ----------------------------------------------------------------- prompt --

def build_prompt(info: RepoInfo, output: str, failed: list[str], nodeids: dict[str, str], suspicious,
                 chains: list[str], files: list[str], lint_findings: list[str], previous: list[dict],
                 max_chars: int = 14_000) -> tuple[str, list[str]]:
    """Assemble the evidence, shrinking lower-value parts until it fits `max_chars`.

    Free tiers cap tokens per minute, so every prompt has a budget. Trimming order: lint findings,
    extra suspicious lines, pytest output, test files, then the least suspicious files. The most
    suspicious file is never cut. Returns the prompt and the files actually shown.
    """
    root = info.root
    knobs = {"lint": True, "sus": len(suspicious), "out": 3500, "test": MAX_TEST_CHARS,
             "files": len(files), "prev": 2500}
    plan = [("lint", False), ("sus", 4), ("out", 1500), ("prev", 900), ("test", 2500), ("files", 2),
            ("files", 1), ("test", 1200), ("out", 600), ("sus", 2)]

    def assemble() -> str:
        parts = [f"## Failing tests ({len(failed)})\n" + "\n".join(f"- {nodeids.get(t, t)}" for t in failed[:20]),
                 "## pytest output\n```\n" + output.strip()[-knobs["out"]:] + "\n```"]
        if suspicious:
            rows = []
            for s in suspicious[: knobs["sus"]]:
                src = (root / s.file).read_text(errors="ignore").splitlines()
                code = src[s.line - 1].strip() if s.line <= len(src) else ""
                rows.append(f"- {s.file}:{s.line} (score {s.score:.2f}): `{code}`")
            parts.append("## Statistical fault localization (Ochiai) across the repo\n"
                         "Lines run mostly by FAILING tests rank highest. A hint, not proof.\n" + "\n".join(rows))
        if chains:
            parts.append("## Call chains (tests -> suspicious function)\n" + "\n".join(f"- {c}" for c in chains))
        if lint_findings and knobs["lint"]:
            parts.append("## Static analysis (ruff)\n" + "\n".join(f"- {f}" for f in lint_findings[:15]))
        for f in files[: knobs["files"]]:
            text = (root / f).read_text(errors="ignore")[:MAX_FILE_CHARS]
            parts.append(f"## {f} (numbered)\n```\n{numbered(text)}\n```")
        failing_test_files = [tf for tf in info.test_files if any(Path(tf).stem in t.split(".") for t in failed)]
        for tf in failing_test_files[:3]:
            parts.append(f"## {tf} (test file, read-only)\n```python\n"
                         f"{(root / tf).read_text(errors='ignore')[:knobs['test']]}\n```")
        for i, att in enumerate(previous, 1):
            parts.append(f"## PREVIOUS ATTEMPT {i} WAS REJECTED\nHypothesis: {att['hypothesis']}\n"
                         f"Patch:\n```diff\n{att['diff'][-knobs['prev']:]}\n```\nResult: {att['summary']}\n"
                         f"```\n{att['output'][-min(1500, knobs['prev']):]}\n```\n"
                         "Reconsider the root cause; do not repeat this change.")
        return "\n\n".join(parts)

    prompt = assemble()
    for knob, value in plan:
        if len(prompt) <= max_chars:
            break
        if knob == "files" and value >= knobs["files"]:
            continue
        knobs[knob] = value
        prompt = assemble()
    return prompt, files[: knobs["files"]]


def _fit_transcript(transcript: list[str], budget: int) -> str:
    """Keep the newest observations whole and shorten older ones to fit the budget."""
    if not transcript:
        return ""
    budget = max(budget, 1500)
    items = list(transcript)
    while sum(len(t) for t in items) > budget and any(len(t) > 400 for t in items[:-1]):
        i = max(range(len(items) - 1), key=lambda k: len(items[k]))
        items[i] = items[i][:350] + "\n(... trimmed to save tokens)"
    joined = "\n\n".join(items)
    return "\n\n## Your investigation so far\n" + joined[-budget:]


# ------------------------------------------------------------- guardrails --

def _guardrails(info: RepoInfo, allowed: set[str], files: dict[str, str]) -> list[Flag]:
    flags: list[Flag] = []
    tests_text = "\n".join((info.root / t).read_text(errors="ignore") for t in info.test_files)
    for path, new in files.items():
        if path in info.test_files:
            flags.append(Flag("test-edited", True, f"patch modifies test file {path}"))
            continue
        if path not in allowed:
            flags.append(Flag("unshown-file", True, f"patch edits {path}, which the model was not shown"))
            continue
        old = (info.root / path).read_text(errors="ignore")
        changed = sum(1 for line in difflib.ndiff(old.splitlines(), new.splitlines()) if line[:1] in "+-")
        for f in check_patch(old, new, tests_text, changed // 2):
            f.detail = f"{path}: {f.detail}"
            flags.append(f)
    return flags


def _affected_tests(coverage: dict[str, dict[int, list[str]]], root: Path, files: dict[str, str],
                    failed: list[str]) -> set[str]:
    """Previously failing tests + every test that executed a line the patch touches."""
    ids = set(failed)
    for path, new in files.items():
        old = (root / path).read_text(errors="ignore").splitlines()
        sm = difflib.SequenceMatcher(a=old, b=new.splitlines())
        for tag, i1, i2, _j1, _j2 in sm.get_opcodes():
            if tag != "equal":
                for ln in range(max(i1, 1), max(i2, i1 + 1) + 1):
                    ids.update(coverage.get(path, {}).get(ln, []))
    return ids


# ------------------------------------------------------------------ agent --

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

        # 2. Dependencies: refuse clearly, or install wheels if the user opted in
        extra_path = None
        if info.missing_imports and not cfg.allow_installed:
            if not cfg.install_deps:
                raise RepoError("This repo imports packages that aren't installed: " + ", ".join(info.missing_imports)
                                + ". Turn on dependency installs (pre-built wheels only) to try it anyway.")
            from .deps import install, requirements_for

            reqs = requirements_for(info.declared_deps, info.missing_imports)
            yield {"type": "step", "text": f"Installing pre-built wheels: {', '.join(reqs)}"}
            t0 = time.time()
            extra_path, cached = install(reqs)
            yield {"type": "deps", "packages": reqs, "cached": cached, "seconds": time.time() - t0}

        # 3. Run the full suite with per-test coverage
        yield {"type": "step", "text": "Running the full test suite with per-test coverage"}
        initial, coverage = run_suite(root, extra_path=extra_path)
        report.initial_run = initial
        yield {"type": "initial_run", "run": initial}
        if initial.all_passed:
            report.fixed, report.note = True, "All tests already pass. Nothing to fix."
            yield {"type": "done", "report": report}
            return report
        if not initial.tests:
            raise RepoError("No tests ran. Check the pytest output for import or collection errors:\n"
                            + initial.output[-600:])

        # 4. Localize across files + call chains
        yield {"type": "step", "text": "Ranking suspicious lines across the repository (Ochiai)"}
        ranking = rank_repo(coverage, initial.passed, initial.failed)
        report.ranking = ranking  # type: ignore[assignment]
        shown = top_files(ranking, cfg.top_k_files) or info.source_files[: cfg.top_k_files]
        suspicious = [s for s in ranking if s.score > 0][: cfg.top_k_lines]
        cmap = codemap.build(root, info.source_files + info.test_files)
        chains = codemap.call_chains(cmap, [(s.file, s.line) for s in suspicious])
        yield {"type": "ranking", "ranking": ranking, "files": shown, "chains": chains}

        # 5. Lint the files we will show
        report.lint_findings = [f"{f}: {x}" for f in shown for x in lint((root / f).read_text(errors="ignore"))]
        yield {"type": "lint", "findings": report.lint_findings}

        tools = Toolbox(info, cmap, initial.nodeids, extra_path)
        system = SYSTEM.format(tools=TOOLS.format(n=cfg.explore_steps) if cfg.explore_steps else "")
        previous: list[dict] = []
        for n in range(1, cfg.max_attempts + 1):
            base, sent = build_prompt(info, initial.output, initial.failed, initial.nodeids, suspicious, chains,
                                      shown, report.lint_findings, previous, cfg.prompt_chars)
            transcript: list[str] = []
            actions: list[tuple[str, str]] = []
            t0 = time.time()
            parsed = None
            for step in range(cfg.explore_steps + 1):
                yield {"type": "step", "text": f"Attempt {n}: asking the model for a root cause and a patch"
                       if step == 0 else f"Attempt {n}: investigating ({step}/{cfg.explore_steps})"}
                tail = _fit_transcript(transcript, cfg.prompt_chars - len(base))
                budget_left = cfg.explore_steps - step
                ask = ("Investigate with one ACTION, or answer in the required format." if budget_left > 0
                       else "No actions left. Answer now in the required format.")
                try:
                    reply = model.chat(system, base + tail + "\n\n" + ask)
                except Exception as exc:
                    report.note = f"Model call failed: {type(exc).__name__}: {exc}"
                    yield {"type": "error", "text": report.note}
                    parsed = None
                    break
                parsed = parse_reply(reply)
                if parsed["action"] and budget_left > 0:
                    verb, arg = parsed["action"]
                    obs = tools.run(verb, arg)
                    actions.append((f"{verb} {arg}", obs.splitlines()[0][:160] if obs else ""))
                    transcript.append(f"ACTION: {verb} {arg}\nOBSERVATION:\n{obs}")
                    yield {"type": "action", "attempt": n, "action": f"{verb} {arg}", "observation": obs}
                    continue
                break
            if parsed is None:
                break

            files = parsed["files"]
            patch = make_patch(root, files) if files else ""
            verification, flags, targeted = None, [], ""
            summary, output = "model returned no FILE blocks", ""
            if files:
                flags = _guardrails(info, set(sent) | tools.opened, files)
                blocking = [f for f in flags if f.blocking]
                if any(f.kind in ("test-edited", "unshown-file", "syntax-error") for f in blocking):
                    summary = "rejected by guardrails before running"
                    output = "\n".join(str(f) for f in blocking)
                else:
                    with tempfile.TemporaryDirectory(prefix="foureyes_patch_") as ptmp:
                        work = Path(ptmp) / "repo"
                        shutil.copytree(root, work, ignore=_IGNORE)
                        for path, content in files.items():
                            (work / path).write_text(content)
                        quick = None
                        if cfg.targeted_first:
                            affected = sorted(initial.nodeids[t] for t in
                                              _affected_tests(coverage, root, files, initial.failed)
                                              if t in initial.nodeids)
                            if affected:
                                yield {"type": "step", "text": f"Attempt {n}: running the {len(affected)} affected "
                                       "tests first"}
                                quick, _ = run_suite(work, with_coverage=False, select=affected, extra_path=extra_path)
                                targeted = f"{quick.summary()} (affected tests)"
                        if quick is not None and not quick.all_passed:
                            verification = quick  # fast rejection: no need for the full suite
                        else:
                            yield {"type": "step", "text": f"Attempt {n}: re-running the full suite"}
                            verification, _ = run_suite(work, with_coverage=False, extra_path=extra_path)
                    summary, output = verification.summary(), verification.output
                    if blocking and verification.all_passed:
                        summary = "tests pass but the patch was REJECTED by guardrails"
                        output = "\n".join(str(f) for f in blocking) + \
                            "\nFix the root cause generally; no hard-coded test values or signature changes."
            attempt = RepoAttempt(n, parsed["hypothesis"], parsed["buggy_lines"], parsed["explanation"],
                                  patch, patch, verification, time.time() - t0, flags, model.name,
                                  files, actions, targeted)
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
    report.model_name = model.name
    yield {"type": "done", "report": report}
    return report


def run_debug_repo(url_or_path: str, model: ChatModel, config: RepoConfig | None = None) -> DebugReport:
    gen = debug_repo(url_or_path, model, config)
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value
