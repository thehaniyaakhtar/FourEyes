"""Command-line interface.

    python -m foureyes path/to/module.py path/to/test_module.py [--write] [--report audit.md]
    python -m foureyes --case vwap --report audit.md        # run a benchmark bug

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
    ap.add_argument("--provider", choices=["groq", "gemini", "openai"])
    ap.add_argument("--model")
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--write", action="store_true", help="overwrite SOURCE with the verified fix")
    ap.add_argument("--report", help="write an audit report (.md or .json)")
    args = ap.parse_args(argv)

    from .llm import model_from_env

    source, tests, src_path = _load(args)
    model = model_from_env(args.provider, args.model)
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
            print(f"  attempt {a.number}: {'ACCEPTED' if a.accepted else 'REJECTED'}: {a.hypothesis}")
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
    return 0 if report.fixed else 1


if __name__ == "__main__":
    raise SystemExit(main())
