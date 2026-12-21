"""Evaluate FourEyes on the benchmark.

  # Fault-localization only (no API key needed):
  python -m bench.run_eval --sbfl-only

  # Full ablation, needs GROQ_API_KEY or GEMINI_API_KEY:
  python -m bench.run_eval --configs naive evidence foureyes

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
from foureyes.agent import AgentConfig, changed_lines, run_debug
from foureyes.localize import FORMULAS, rank_lines, rank_of
from foureyes.sandbox import run_tests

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
    from foureyes.llm import model_from_env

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
                  f"attempts={len(report.attempts)}" + (f"  note: {report.note[:200]}" if not report.attempts else ""))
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


# ----------------------------------------------------------- repo mode --

def eval_repos_sbfl() -> dict:
    """Where does the true bug line rank across the whole repo? (no LLM)"""
    import tempfile

    from bench.repo_cases import REPO_CASES
    from foureyes.repo import download, parse_url, rank_repo, rank_of_file_line, run_suite, top_files

    rows = []
    for case in REPO_CASES:
        with tempfile.TemporaryDirectory() as tmp:
            root = download(parse_url(case["url"]), Path(tmp))
            run, cov = run_suite(root)
            ranking = rank_repo(cov, run.passed, run.failed)
            n_lines = sum(len(v) for v in cov.values())
            rank = rank_of_file_line(case["bug"], ranking)
            rows.append({"case": case["name"], "bug": f"{case['bug'][0]}:{case['bug'][1]}", "rank": rank,
                         "executed_lines": n_lines, "bug_file_sent": case["bug"][0] in top_files(ranking)})
    return {"rows": rows}


def print_repos_sbfl(res: dict) -> str:
    lines = ["Repo-level fault localization on ledgerkit (no LLM). Rank of the real bug line among every "
             "executed line in the repo.", "",
             "| Case | Bug | Rank | Executed lines | Bug file sent to model |", "|---|---|---|---|---|"]
    for r in res["rows"]:
        lines.append(f"| {r['case']} | {r['bug']} | {r['rank'] or '-'} | {r['executed_lines']} | "
                     f"{'yes' if r['bug_file_sent'] else 'no'} |")
    text = "\n".join(lines)
    print(text)
    return text


def _hidden_check(case: dict, files: dict[str, str]) -> bool:
    """Apply the patch to a fresh download, add the hidden tests, run everything."""
    import tempfile

    from bench.repo_cases import HIDDEN_PATH
    from foureyes.repo import download, parse_url, run_suite

    with tempfile.TemporaryDirectory() as tmp:
        root = download(parse_url(case["url"]), Path(tmp))
        for path, content in files.items():
            (root / path).write_text(content)
        (root / HIDDEN_PATH).write_text(case["hidden"])
        result, _ = run_suite(root, with_coverage=False)
        return result.all_passed


def _near(guess: str, truth: tuple[str, int]) -> bool:
    """First suspected line is in the right file and within one line of the bug."""
    file, _, line = guess.rpartition(":")
    return file == truth[0] and line.isdigit() and abs(int(line) - truth[1]) <= 1


def eval_repos_agent(configs: dict[str, int], sleep: float) -> dict:
    """Fixed context (explore=0) vs investigating agent, scored on hidden tests."""
    from bench.repo_cases import REPO_CASES
    from foureyes.llm import model_from_env
    from foureyes.repo_agent import RepoConfig, run_debug_repo

    out: dict = {"configs": {}}
    for name, explore in configs.items():
        model = model_from_env()
        rows = []
        for case in REPO_CASES:
            report = run_debug_repo(case["url"], model, RepoConfig(explore_steps=explore))
            a = report.final_attempt
            first = report.attempts[0] if report.attempts else None
            correct = bool(report.fixed and a and _hidden_check(case, a.files))
            rows.append({
                "case": case["name"], "fixed": report.fixed, "correct": correct,
                "loc1": bool(first and first.buggy_lines and _near(first.buggy_lines[0], case["bug"])),
                "attempts": len(report.attempts),
                "actions": sum(len(getattr(x, "actions", [])) for x in report.attempts),
                "answered_by": [x.answered_by for x in report.attempts],
                "first_guess": first.buggy_lines[:2] if first else [],
                "hypothesis": a.hypothesis if a else "", "patch": report.final_source or "",
            })
            if not report.attempts:
                print(f"    note: {report.note[:200]}")
            print(f"[{name}] {case['name']:<32} fixed={report.fixed!s:<5} correct={correct!s:<5} "
                  f"attempts={len(report.attempts)} actions={rows[-1]['actions']} by={rows[-1]['answered_by']}")
            print("    patch:\n" + "\n".join("      " + ln for ln in (report.final_source or "(none)").splitlines()))
            time.sleep(sleep)
        n = len(rows)
        out["model"] = model.name
        out["configs"][name] = {"n": n, "fixed": sum(r["fixed"] for r in rows),
                                "correct": sum(r["correct"] for r in rows), "loc1": sum(r["loc1"] for r in rows),
                                "actions_total": sum(r["actions"] for r in rows),
                                "calls_per_case": round(model.usage.calls / n, 2), "rows": rows}
    return out


def print_repos_agent(res: dict) -> str:
    lines = [f"Model: {res.get('model')}", "",
             "| Config | Fixed (repo suite) | Correct (+ hidden tests) | First guess within 1 line | "
             "Investigation actions | LLM calls/case |", "|---|---|---|---|---|---|"]
    for name, c in res["configs"].items():
        n = c["n"]
        lines.append(f"| {name} | {c['fixed']}/{n} | {c['correct']}/{n} | {c['loc1']}/{n} | "
                     f"{c.get('actions_total', '-')} | {c['calls_per_case']} |")
    text = "\n".join(lines)
    print(text)
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sbfl-only", action="store_true")
    ap.add_argument("--configs", nargs="+", default=["naive", "evidence", "foureyes"])
    ap.add_argument("--sleep", type=float, default=2.0, help="seconds between cases (rate limits)")
    ap.add_argument("--limit", type=int, default=None, help="only run the first N cases")
    ap.add_argument("--repos", action="store_true", help="repo-level benchmark on the ledgerkit branches")
    args = ap.parse_args()

    RESULTS_DIR.mkdir(exist_ok=True)
    import os
    import re
    pinned = os.environ.get("FOUREYES_MODEL")  # e.g. a small model: results saved separately
    if args.repos and args.sbfl_only:
        res = eval_repos_sbfl()
        md = print_repos_sbfl(res)
        stem = "repo_sbfl"
    elif args.repos:
        res = eval_repos_agent({"fixed-context": 0, "investigating": 2}, args.sleep)
        md = print_repos_agent(res)
        stem = "repo_agent"
        if not any(r["attempts"] for c in res["configs"].values() for r in c["rows"]):
            raise SystemExit("No model call succeeded, so these results are not saved.")
    elif args.sbfl_only:
        res = eval_sbfl()
        md = print_sbfl(res)
        stem = "sbfl"
    else:
        res = eval_agent(args.configs, args.sleep, args.limit)
        md = print_agent(res)
        stem = "agent"
        if not any(r["attempts"] for c in res["configs"].values() for r in c["rows"]):
            raise SystemExit("No model call succeeded, so these results are not saved. See the notes above.")
    if pinned and not args.sbfl_only:
        stem += "-" + re.sub(r"[^a-z0-9]+", "-", pinned.lower()).strip("-")
    (RESULTS_DIR / f"{stem}.json").write_text(json.dumps(res, indent=2))
    (RESULTS_DIR / f"{stem}.md").write_text(md + "\n")
    print(f"\nSaved to {RESULTS_DIR}/{stem}.json and .md")


if __name__ == "__main__":
    main()
