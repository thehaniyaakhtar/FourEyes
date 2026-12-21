# FourEyes: no AI fix ships without a second pair of eyes

[![CI](https://github.com/thehaniyaakhtar/FourEyes/actions/workflows/ci.yml/badge.svg)](https://github.com/thehaniyaakhtar/FourEyes/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-14213D)
![License: MIT](https://img.shields.io/badge/license-MIT-14213D)

**Live demo:** _add your Streamlit URL here after deploying ([docs/DEPLOY.md](docs/DEPLOY.md))_

Anyone can ask an AI to fix their code. The hard part is knowing whether the fix is right.

Banks solve the same problem for people with the **four-eyes (maker–checker) principle**: whoever makes a
change can't be the one who approves it. FourEyes applies that rule to AI-written code. The **LLM is the
maker**: it diagnoses the bug and proposes a patch. **Tests and guardrails are the checker**: the patch is
only accepted if they agree. **A human is the approver**, with a full audit record to sign off on.

![FourEyes: a bug is found, fixed and verified](docs/hero.gif)

## Fix a GitHub repo

Paste a link to a public repository. FourEyes downloads it, runs the whole test suite with per-test
coverage, ranks suspicious lines **across every file**, sends only the most suspicious files to the
model, verifies the patch against the full suite and the guardrails, and hands you a patch:

```bash
git apply foureyes-fix.patch
```

![Repo mode: the failing tests are in test_bonds.py, but the ranking finds the cause in daycount.py](docs/repo-evidence.png)

In the demo above the failing tests are in `test_bonds.py`, but line 21 of `daycount.py` ranks first.
The error shows up in one file and the cause is in another, and the statistics find the cause.

![Repo mode verdict with maker, checker and approver signatures](docs/repo-verdict.png)

**Try it on the demo repo** [ledgerkit](https://github.com/thehaniyaakhtar/ledgerkit), a small
fixed-income and risk library with planted bugs:

| Link | Symptom |
|---|---|
| `https://github.com/thehaniyaakhtar/ledgerkit` | bond accrued interest is wrong (cause is in another file) |
| `https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/fx-cross-rate` | currency conversions are wrong |
| `https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/var-off-by-one` | Value-at-Risk is understated |

**Limits, on purpose.** Repo mode is built to stay fast and safe, so it says no clearly instead of
trying everything:

- Public GitHub repositories with Python code and pytest tests.
- **Dependencies are not installed.** The suite must run on the standard library plus pytest. That keeps
  each run to seconds and means nobody's install scripts run on the server. If a repo imports something
  like numpy, FourEyes names the package and stops.
- Up to 2 MB, 150 Python files, and a test suite that finishes within 60 seconds.
- Only the 3 most suspicious files are sent to the model (plus the failing test files, read-only).
- You get a patch to review and apply. FourEyes never pushes to the repository.

## What happens when you click "Find and fix the bug"

| Step | What it does | Why |
|---|---|---|
| 1. Run tests in a sandbox | Separate process, CPU/memory/time limits, empty environment; `coverage.py` records which test ran which line | Real evidence, and user code can't read the API key |
| 2. Static analysis | `ruff` bug rules (undefined names, unused variables, bugbear) | Free clues before spending an AI call |
| 3. Fault localization | Ochiai spectrum-based scoring ranks lines run mostly by failing tests | A cheap statistical prior that focuses the model |
| 4. LLM hypothesis + patch | Model must state root cause, suspected lines, explanation and a full corrected file | Forces reasoning, and the output can be parsed |
| 5. Verify | Patch must pass every test **and** the guardrails | Tests can be gamed; guardrails catch the common tricks |
| Retry | Rejections go back to the model with the failure and the rejected diff | The agent learns from its own failed attempts |
| Audit report | Markdown/JSON record of inputs, model, evidence, each attempt, verification and decision | Automated changes in regulated environments need a trail and a human sign-off |

![A run where the first patch is caught gaming the tests](docs/run.png)

*Example run: the first patch hard-codes the expected answer for the test input. It passes the tests,
but the guardrails reject it. The second patch fixes the root cause.*

## Guardrails

Passing tests is necessary but not sufficient. Every patch is also checked for:

- **Test gaming** (blocking): new constants in the patch that were copied from test assertions.
- **Signature changes** (blocking): a public function removed, renamed or with changed parameters.
- **Large rewrites** (advisory): more than half the file changed, so flag it for careful review.
- **Test edits and unshown files** (blocking, repo mode): the model may not change tests, or files it wasn't shown.

The test-gaming check only looks at a test's *expected answers*: the bare value after `==`, or inside
`pytest.approx`. An earlier version flagged any constant shared with the tests, and on ledgerkit it
rejected the correct fix (`/ 360` → `/ 365`) because a test computes `182 / 365`. Refining it fixed that
false alarm, and patches that hard-code the expected answer are still caught.

All 21 reference fixes in the benchmark pass the guardrails, so they don't fire on legitimate fixes.

## Benchmark

21 seeded bugs, mostly in finance logic: VWAP, max drawdown, loan amortization, fee tiers, daily
returns, portfolio weights, business days. Each has **visible tests** (the agent sees them) and
**hidden tests** (30 in total, used only for scoring).

- **Plausible** = passes the visible tests. **Correct** = also passes the hidden tests.
- The gap between them measures overfitting to the tests, a known problem in automated program repair.
- `python -m bench.validate` checks the benchmark itself: every bug really fails and every reference fix really passes.

![Benchmark tab](docs/benchmark.png)

### Fault localization alone (no LLM)

| Formula | Bug in top 1 | Top 3 | Top 5 | Mean EXAM (lower is better) |
|---|---|---|---|---|
| **Ochiai** (default) | 5/21 | 12/21 | 15/21 | 0.73 |
| Tarantula | 5/21 | 12/21 | 14/21 | 0.74 |
| DStar | 2/21 | 8/21 | 13/21 | 0.88 |

Statistics alone is a weak debugger for small programs, because lines tie when only two or three tests exist.
That's why it's used as a hint for the model rather than as the answer.

### Agent ablation

`python -m bench.run_eval` (needs a free Groq key) compares three configurations and writes the table to
`bench/results/agent.md`, which the app's Benchmark tab picks up automatically.

| Config | What the model gets |
|---|---|
| `naive` | code + tests, one answer (the "paste it into a chatbot" baseline) |
| `evidence` | + real test failures, lint findings and suspicious lines |
| `foureyes` | + verification, guardrails and up to 3 retries with feedback |

## Four ways to use it

**Web app**

```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # paste a free Groq key
streamlit run app.py
```

**Web app, repo mode:** the "Fix a GitHub repo" tab (see above).

**Command line**

```bash
export GROQ_API_KEY=gsk_...
python -m foureyes path/to/pricing.py path/to/test_pricing.py --write --report audit.md
python -m foureyes --case vwap --report audit.md            # try a benchmark bug
python -m foureyes --repo https://github.com/thehaniyaakhtar/ledgerkit --patch fix.patch --report audit.md
```

Exit code is 0 when a verified fix is found, so it can gate a script or CI job.

**GitHub Actions**

- `CI` runs on every push: lint, 28 unit tests, benchmark integrity and the fault-localization benchmark.
- `Autofix` is run by hand from the Actions tab: paste a repo link (or pick a benchmark bug), the agent
  fixes it, and the audit report and patch appear in the run summary and as downloadable artifacts. It needs
  a `GROQ_API_KEY` repository secret.

## Project layout

```
app.py                  Streamlit UI
foureyes/
  sandbox.py            isolated pytest runner with per-test coverage
  static.py             syntax check + ruff findings
  localize.py           Ochiai, Tarantula, DStar and ranking
  prompts.py            system prompt and evidence formatting
  llm.py                one client for any OpenAI-compatible API (Groq, Gemini, OpenAI) + a fake for tests
  agent.py              evidence -> hypothesis -> patch -> verify -> retry (single file)
  repo.py               GitHub download, safety limits, full-suite run, cross-file ranking
  repo_agent.py         the same loop across a repository, producing a git-apply-able patch
  guardrails.py         test-gaming, signature and rewrite-size checks
  report.py             audit trail (Markdown and JSON)
  ui.py                 HTML/CSS components for the app
  __main__.py           command-line interface
bench/                  21 cases, integrity check, evaluation harness, results
tests/                  unit tests (the LLM is faked, so no key needed)
.github/workflows/      CI and on-demand autofix
docs/                   deploy guide and architecture notes
```

## Limitations and next steps

- Repo mode skips dependency installs on purpose. Next: an opt-in mode that installs pinned dependencies in a
  cached container.
- Files are picked by test coverage only. Next: add the call graph and embeddings for bugs that tests barely touch.
- Process-level sandbox, no network isolation. Next: gVisor, Firecracker or a locked-down container.
- Needs a failing test. Next: generate a reproducing test from a bug report or stack trace first.
- Small hand-made benchmark. Next: evaluate on QuixBugs or a SWE-bench Lite subset.
- Autofix is triggered by hand. Next: trigger it from a failing CI job and open a pull request with the verified patch.
