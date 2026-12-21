"""Command-line interface.

    python -m foureyes path/to/module.py path/to/test_module.py [--write] [--report audit.md]
    python -m foureyes --case vwap --report audit.md        # run a benchmark bug
    python -m foureyes --repo https://github.com/owner/repo --patch fix.patch --report audit.md

Exit code 0 = verified fix found (or nothing to fix), 1 = no verified fix.
The tests must import from `solution`, or from the module's own name
(that import is rewritten automatically).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .agent import AgentConfig, debug
from .report import to_json, to_markdown


def _load(args) -> tuple[str, str, Path | None]:
    if args.case:
        from bench.cases import CASES

        case = next((c for c in CASES if c["name"] == args.case), None)
        if case is None:
            sys.exit(f"Unknown case '{args.case}'. Options: {', '.join(c['name'] for c in CASES)}")
        return case["buggy"], case["visible"], None
    if not (args.source and args.tests):
        sys.exit("Give SOURCE and TESTS files, or --case NAME.")
    src_path, test_path = Path(args.source), Path(args.tests)
    tests = test_path.read_text()
    module = src_path.stem
    if module != "solution":  # let tests use the real module name
        tests = re.sub(rf"\b(from|import)\s+{re.escape(module)}\b", r"\1 solution", tests)
    return src_path.read_text(), tests, src_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="foureyes", description="Test-verified AI debugging.")
    ap.add_argument("source", nargs="?")
    ap.add_argument("tests", nargs="?")
    ap.add_argument("--case", help="run a benchmark case by name instead of files")
    ap.add_argument("--repo", help="debug a public GitHub repo (URL) or a local folder")
    ap.add_argument("--patch", help="with --repo: write the verified fix as a git-apply-able patch")
    ap.add_argument("--explore", type=int, default=2, help="with --repo: investigation actions per attempt (0 = off)")
    ap.add_argument("--install-deps", action="store_true", help="with --repo: install pre-built wheels for imports")
    ap.add_argument("--allow-installed", action="store_true",
                    help="with --repo: trust dependencies already installed in this environment (CI mode)")
    ap.add_argument("--provider", choices=["auto", "groq", "gemini", "openrouter", "openai", "replay"],
                    help="default: auto, which chains every provider that has a key and switches when one is busy")
    ap.add_argument("--model")
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--write", action="store_true", help="overwrite SOURCE with the verified fix")
    ap.add_argument("--report", help="write an audit report (.md or .json)")
    ap.add_argument("--model-file", help="write the name of the model that produced the result to this file")
    ap.add_argument("--record", nargs="?", const="auto",
                    help="save the model's replies so the run can be replayed (default: recordings/<target>.json)")
    args = ap.parse_args(argv)

    from .llm import model_from_env

    def make_model():
        m = model_from_env(args.provider, args.model)
        if hasattr(m, "chain"):
            print(f"  providers: {m.chain}")
        if hasattr(m, "notify"):
            m.notify = lambda msg: print(f"  ! {msg}", flush=True)
        return m

    if args.repo:
        return _main_repo(args, make_model())

    source, tests, src_path = _load(args)
    model = make_model()
    cfg = AgentConfig(max_attempts=args.attempts)

    gen, report = debug(source, tests, model, cfg), None
    while True:
        try:
            ev = next(gen)
        except StopIteration as stop:
            report = stop.value
            break
        if ev["type"] == "step":
            print(f"  · {ev['text']}")
        elif ev["type"] == "initial_run":
            print(f"  original code: {ev['run'].summary()}")
        elif ev["type"] == "attempt":
            a = ev["attempt"]
            print(f"  attempt {a.number} ({a.answered_by}): {'ACCEPTED' if a.accepted else 'REJECTED'}: {a.hypothesis}")
            for f in a.flags:
                print(f"    guardrail {f}")
        elif ev["type"] == "error":
            print(f"  error: {ev['text']}")

    if report.fixed and report.attempts:
        print("\n" + report.final_attempt.diff)
        print(f"VERIFIED: {report.final_attempt.verification.summary()}")
        if args.write and src_path:
            src_path.write_text(report.final_source)
            print(f"wrote fix to {src_path}")
    else:
        print(report.note)

    if args.report:
        out = Path(args.report)
        out.write_text(to_json(report, tests, cfg) if out.suffix == ".json" else to_markdown(report, tests, cfg))
        print(f"audit report: {out}")
    _record(args, args.case or args.source or "snippet", model, report)
    return 0 if report.fixed else 1


def _record(args, target: str, model, report) -> None:
    if args.model_file:
        Path(args.model_file).write_text(model.name)
    if not args.record:
        return
    replies = getattr(model, "reply_log", None)
    if not replies:
        print("nothing recorded: --record needs a real model (replayed runs are not re-recorded)")
        return
    from .recordings import save

    path = save(target, model.name, replies, report.fixed, None if args.record == "auto" else Path(args.record))
    print(f"recorded {len(replies)} model replies to {path}")


def _main_repo(args, model) -> int:
    from .repo import LIMITS
    from .repo_agent import RepoConfig, debug_repo

    print("Repo mode limits:\n" + "\n".join(f"  - {x}" for x in LIMITS) + "\n")
    cfg = RepoConfig(max_attempts=args.attempts, explore_steps=args.explore, install_deps=args.install_deps,
                     allow_installed=args.allow_installed)
    gen, report = debug_repo(args.repo, model, cfg), None
    while True:
        try:
            ev = next(gen)
        except StopIteration as stop:
            report = stop.value
            break
        if ev["type"] == "step":
            print(f"  · {ev['text']}")
        elif ev["type"] == "repo":
            i = ev["info"]
            print(f"  found {len(i.source_files)} source files and {len(i.test_files)} test files")
        elif ev["type"] == "initial_run":
            print(f"  test suite: {ev['run'].summary()}")
        elif ev["type"] == "ranking" and ev["ranking"]:
            top = ev["ranking"][0]
            print(f"  most suspicious: {top.file}:{top.line} (Ochiai {top.score:.2f}); "
                  f"sending {', '.join(ev['files'])}")
        elif ev["type"] == "deps":
            how = "from cache" if ev["cached"] else f"in {ev['seconds']:.0f} s"
            print(f"  installed {', '.join(ev['packages'])} {how}")
        elif ev["type"] == "action":
            print(f"    investigates: {ev['action']}")
        elif ev["type"] == "attempt":
            a = ev["attempt"]
            print(f"  attempt {a.number} ({a.answered_by}): {'ACCEPTED' if a.accepted else 'REJECTED'}: {a.hypothesis}")
            if getattr(a, "targeted", ""):
                print(f"    {a.targeted}")
            for f in a.flags:
                print(f"    guardrail {f}")
        elif ev["type"] == "error":
            print(f"  error: {ev['text']}")
    if report.fixed and report.final_source:
        print("\n" + report.final_source)
        print(f"VERIFIED: {report.final_attempt.verification.summary()}")
        if args.patch:
            Path(args.patch).write_text(report.final_source)
            print(f"patch written to {args.patch} (apply with: git apply {args.patch})")
    else:
        print(report.note)
    if args.report:
        out = Path(args.report)
        out.write_text(to_json(report, "", AgentConfig()) if out.suffix == ".json"
                       else to_markdown(report, "", AgentConfig()))
        print(f"audit report: {out}")
    _record(args, args.repo, model, report)
    return 0 if report.fixed else 1


if __name__ == "__main__":
    raise SystemExit(main())
