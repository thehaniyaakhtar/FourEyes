"""Evaluate FixProof on the benchmark.

  # Fault-localization only (no API key needed):
  python -m bench.run_eval --sbfl-only

  # Full ablation, needs GROQ_API_KEY or GEMINI_API_KEY:
  python -m bench.run_eval --configs naive evidence fixproof

Metrics
  plausible  - patch passes the VISIBLE tests (what the agent can check)
  correct    - patch ALSO passes the HIDDEN tests (true fix, not test-gaming)
  loc@1      - model's first BUGGY_LINES guess is a real buggy line
  calls/case - LLM calls used (cost proxy)
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from bench.cases import CASES, fixed_source
from fixproof.agent import AgentConfig, changed_lines, run_debug
from fixproof.localize import FORMULAS, rank_lines, rank_of
from fixproof.sandbox import run_tests

RESULTS_DIR = Path(__file__).parent / "results"


def ground_truth_lines(case: dict) -> list[int]:
    return changed_lines(case["buggy"], fixed_source(case))


# --------------------------------------------------------------- SBFL only --


def eval_sbfl() -> dict:
    rows = []
    for case in CASES:
        run = run_tests(case["buggy"], case["visible"], with_coverage=True)
        truth = ground_truth_lines(case)
        n_exec = len(run.coverage)
        row = {"case": case["name"], "category": case["category"], "truth": truth,
               "executable_lines": n_exec, "ranks": {}}
        for formula in FORMULAS:
            ranking = rank_lines(run.coverage, run.passed, run.failed, formula) if run.failed else []
            row["ranks"][formula] = rank_of(truth, ranking) if ranking else None
        rows.append(row)

    summary = {}
    for formula in FORMULAS:
        ranks = [r["ranks"][formula] for r in rows]
        exam = [  # fraction of executed lines a developer reads before the bug
            (r["ranks"][formula] / r["executable_lines"]) if r["ranks"][formula] else 1.0
            for r in rows
        ]
        summary[formula] = {
            "top1": sum(1 for k in ranks if k and k <= 1),
            "top3": sum(1 for k in ranks if k and k <= 3),
            "top5": sum(1 for k in ranks if k and k <= 5),
            "not_localized": sum(1 for k in ranks if not k),
            "mean_exam": round(statistics.mean(exam), 3),
        }
    return {"n": len(rows), "summary": summary, "rows": rows}


def print_sbfl(res: dict) -> str:
    n = res["n"]
    lines = [
        f"Fault localization on {n} bugs (no LLM). Lower EXAM = better.",
        "",
        "| Formula | Top-1 | Top-3 | Top-5 | Not localized | Mean EXAM |",
        "|---|---|---|---|---|---|",
    ]
    for f, s in res["summary"].items():
        lines.append(f"| {f} | {s['top1']}/{n} | {s['top3']}/{n} | {s['top5']}/{n} | "
                     f"{s['not_localized']} | {s['mean_exam']} |")
    lines += ["", "| Case | Bug line(s) | Ochiai rank | Tarantula | DStar |", "|---|---|---|---|---|"]
    for r in res["rows"]:
        k = r["ranks"]
        lines.append(f"| {r['case']} | {r['truth']} | {k['ochiai'] or '-'} | "
                     f"{k['tarantula'] or '-'} | {k['dstar'] or '-'} |")
    text = "\n".join(lines)
    print(text)
    return text


# ------------------------------------------------------------- full agent --


def eval_agent(config_names: list[str], sleep: float, limit: int | None) -> dict:
    from fixproof.llm import model_from_env

    out: dict = {"configs": {}, "started": datetime.now(timezone.utc).isoformat()}
    cases = CASES[:limit] if limit else CASES
    for name in config_names:
        model = model_from_env()
        out["model"] = model.name
        rows = []
        for case in cases:
            t0 = time.time()
            report = run_debug(case["buggy"], case["visible"], model, AgentConfig.preset(name))
            truth = set(ground_truth_lines(case))
            last = report.final_attempt
            final = last.patched_source if last else ""
            plausible = report.fixed
            correct = plausible and run_tests(final, case["hidden"], with_coverage=False).all_passed
            first_guess = report.attempts[0].buggy_lines[:1] if report.attempts else []
            rows.append({
                "case": case["name"], "plausible": plausible, "correct": correct,
                "attempts": len(report.attempts), "loc1": bool(set(first_guess) & truth),
                "seconds": round(time.time() - t0, 1), "note": report.note,
            })
            print(f"[{name}] {case['name']:<24} plausible={plausible!s:<5} correct={correct!s:<5} "
                  f"attempts={len(report.attempts)}")
            time.sleep(sleep)  # stay under free-tier rate limits
        n = len(rows)
        out["configs"][name] = {
            "n": n,
            "plausible": sum(r["plausible"] for r in rows),
            "correct": sum(r["correct"] for r in rows),
            "loc1": sum(r["loc1"] for r in rows),
            "calls_per_case": round(model.usage.calls / n, 2),
            "tokens": model.usage.prompt_tokens + model.usage.completion_tokens,
            "rows": rows,
        }
    return out


def print_agent(res: dict) -> str:
    lines = [f"Model: {res.get('model')}", "",
             "| Config | Plausible (visible tests) | Correct (hidden tests) | Loc@1 | LLM calls/case |",
             "|---|---|---|---|---|"]
    for name, c in res["configs"].items():
        n = c["n"]
        lines.append(f"| {name} | {c['plausible']}/{n} | {c['correct']}/{n} | {c['loc1']}/{n} | "
                     f"{c['calls_per_case']} |")
    text = "\n".join(lines)
    print(text)
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sbfl-only", action="store_true")
    ap.add_argument("--configs", nargs="+", default=["naive", "evidence", "fixproof"])
    ap.add_argument("--sleep", type=float, default=2.0, help="seconds between cases (rate limits)")
    ap.add_argument("--limit", type=int, default=None, help="only run the first N cases")
    args = ap.parse_args()

    RESULTS_DIR.mkdir(exist_ok=True)
    if args.sbfl_only:
        res = eval_sbfl()
        md = print_sbfl(res)
        stem = "sbfl"
    else:
        res = eval_agent(args.configs, args.sleep, args.limit)
        md = print_agent(res)
        stem = "agent"
    (RESULTS_DIR / f"{stem}.json").write_text(json.dumps(res, indent=2))
    (RESULTS_DIR / f"{stem}.md").write_text(md + "\n")
    print(f"\nSaved to {RESULTS_DIR}/{stem}.json and .md")


if __name__ == "__main__":
    main()
