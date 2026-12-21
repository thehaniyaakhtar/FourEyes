"""Open a pull request with a verified FourEyes patch (used by the GitHub Action).

    python -m foureyes.pr --patch fix.patch --report audit.md --base main

Creates a branch, applies the patch, commits, pushes and opens a PR whose description is
the audit report. It never merges: a human reviewer is the final signature.
Needs `git` and the GitHub CLI `gh` (preinstalled on GitHub runners) with GH_TOKEN set.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

BOT_NAME = "foureyes[bot]"
BOT_EMAIL = "foureyes-bot@users.noreply.github.com"


def _run(*cmd: str, cwd: Path) -> str:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:3])} failed: {(proc.stderr or proc.stdout).strip()[:500]}")
    return proc.stdout.strip()


def pr_body(report_md: str, maker: str = "the model") -> str:
    return (
        "### FourEyes: a verified fix for failing tests\n\n"
        "| Role | Who | Status |\n|---|---|---|\n"
        f"| Maker | {maker} | proposed this patch |\n"
        "| Checker | test suite + guardrails | passed |\n"
        "| Approver | **you** | review, then merge or close |\n\n"
        "This pull request was opened automatically and will never be merged automatically.\n\n"
        "<details><summary>Audit report</summary>\n\n" + report_md + "\n\n</details>\n"
    )


def open_pr(repo: Path, patch: Path, report: Path, base: str | None = None, branch: str | None = None,
            maker: str = "the model") -> str:
    patch, report = patch.resolve(), report.resolve()
    base = base or _run("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=repo)
    branch = branch or f"foureyes/fix-{os.environ.get('GITHUB_RUN_ID', int(time.time()))}"
    _run("git", "checkout", "-b", branch, cwd=repo)
    _run("git", "apply", "--index", str(patch), cwd=repo)
    _run("git", "-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}", "commit", "-m",
         "FourEyes: verified fix for failing tests", "-m", "Proposed by FourEyes; requires human review.",
         cwd=repo)
    _run("git", "push", "origin", branch, cwd=repo)
    body = repo / ".foureyes-pr-body.md"
    body.write_text(pr_body(report.read_text(), maker))
    try:
        return _run("gh", "pr", "create", "--base", base, "--head", branch,
                    "--title", "FourEyes: verified fix for failing tests", "--body-file", str(body), cwd=repo)
    finally:
        body.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="foureyes.pr")
    ap.add_argument("--patch", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--base")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--maker", default="the model")
    args = ap.parse_args(argv)
    try:
        url = open_pr(Path(args.repo), Path(args.patch), Path(args.report), args.base, maker=args.maker)
    except RuntimeError as exc:
        print(f"Could not open the pull request: {exc}", file=sys.stderr)
        if "not permitted to create" in str(exc) or "403" in str(exc):
            print("Enable Settings > Actions > General > 'Allow GitHub Actions to create and approve pull "
                  "requests', and give the workflow `contents: write` and `pull-requests: write`.", file=sys.stderr)
        return 1
    print(f"Opened {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
