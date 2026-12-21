# FourEyes: no AI fix ships without a second pair of eyes

[![CI](https://github.com/thehaniyaakhtar/FourEyes/actions/workflows/ci.yml/badge.svg)](https://github.com/thehaniyaakhtar/FourEyes/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-14213D)
![License: MIT](https://img.shields.io/badge/license-MIT-14213D)

**Live demo:** [foureyes.streamlit.app](https://foureyes.streamlit.app)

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

![The model investigates (CALLERS, RUN), tries to edit a test and is blocked, then its real fix passes the affected tests and the full suite](docs/repo-verdict.png)

**Try it on the demo repo** [ledgerkit](https://github.com/thehaniyaakhtar/ledgerkit), a small
fixed-income and risk library with planted bugs:

| Link | Symptom |
|---|---|
| `https://github.com/thehaniyaakhtar/ledgerkit` | bond accrued interest is wrong (cause is in another file) |
| `https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/fx-cross-rate` | currency conversions are wrong |
| `https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/var-off-by-one` | Value-at-Risk is understated |

### What repo mode can handle

| Area | What it does | Why it's built this way |
|---|---|---|
| Test frameworks | pytest and `unittest` test suites | pytest runs both, so both get per-test coverage |
| Dependencies | Off by default. Optional switch installs **pre-built wheels only**: at most 8 packages, cached by exact requirement list, installed with `uv` | Wheels mean nothing is compiled and no `setup.py` runs; the cache makes repeat runs instant. Unusual requirements (URLs, `--index-url`, paths) are refused |
| Size and time | Up to 2 MB, 150 Python files, 60 s per suite run | Free hosting stays responsive |
| Fast checking | A patch first runs only the **affected tests** (previously failing tests plus every test that executed a changed line). If they fail it is rejected in seconds; if they pass, the full suite confirms | Bad patches fail fast; good ones still get the full check |
| Model context | The 3 most suspicious files, the **call chain** from failing tests to the suspicious code, and the failing test files (read-only) | Enough to reason about cross-file bugs without sending the whole repo |
| Investigation | The model may take up to 2 actions per attempt (configurable; each action re-sends the prompt, which matters on free tiers): `OPEN` a file, `SEARCH` the code, list `CALLERS` of a function, `RUN` one test. Files it opens become editable | It investigates like a developer instead of guessing from a fixed snapshot |
| Changing the repo | The web app returns a patch. The GitHub Action opens a **pull request**. Nothing is ever merged automatically | The four-eyes principle: a human is the approver |

If a repo is outside these limits, FourEyes stops with a specific reason (too big, needs numpy and installs
are off, no tests) rather than failing slowly.

### Repo-level benchmark (no LLM)

Where the real bug line ranks among **every executed line in the repository** (41 lines), before any AI is involved:

| Case | Bug | Rank | Bug file sent to the model |
|---|---|---|---|
| daycount ACT/365F (cross-file) | `ledgerkit/daycount.py:21` | 1 | yes |
| FX cross rate | `ledgerkit/fx.py:10` | 2 | yes |
| VaR off-by-one | `ledgerkit/risk.py:16` | 3 | yes |

### Repo-level results with a real model (`groq:openai/gpt-oss-120b`)

Each ledgerkit bug also has **hidden tests** that are added only when scoring, so a fix counts as correct only if it
passes checks the agent never saw.

| Config | Fixed (repo suite) | Correct (+ hidden tests) | First guess within 1 line of the bug | Investigation actions used |
|---|---|---|---|---|
| fixed context | 3/3 | 3/3 | 3/3 | – |
| investigating (up to 2 actions) | 3/3 | 3/3 | 3/3 | 0 |

Two honest notes. An earlier version of this benchmark checked correctness by looking for one exact line of code
and scored a valid alternative VaR fix (`k = ... - 1` instead of `ordered[k - 1]`) as wrong; hidden tests fixed
that. And on these three bugs the model never chose to investigate, so they don't yet show whether investigation
helps: that needs harder, more spread-out bugs.

## Open pull requests automatically (GitHub Action)

FourEyes is also a GitHub Action. Add it to any Python repo, and when the tests fail it finds the bug,
verifies a fix and **opens a pull request** whose description is the audit report. A person reviews and merges.

```yaml
- uses: thehaniyaakhtar/FourEyes@main
  with:
    groq-api-key: ${{ secrets.GROQ_API_KEY }}
    gemini-api-key: ${{ secrets.GEMINI_API_KEY }}          # optional fallbacks
    openrouter-api-key: ${{ secrets.OPENROUTER_API_KEY }}
```

A complete workflow that runs after your CI fails is in [docs/examples/foureyes-autofix.yml](docs/examples/foureyes-autofix.yml),
and [ledgerkit](https://github.com/thehaniyaakhtar/ledgerkit/blob/main/.github/workflows/foureyes.yml) has one you
can run from its Actions tab. In CI mode it uses the dependencies your workflow already installed, so the
wheels-only rule doesn't apply there. Opening pull requests needs **Settings → Actions → General → "Allow GitHub
Actions to create and approve pull requests"**.

FourEyes' own CI runs this Action on every push against ledgerkit, with recorded model replies
(`provider: replay`), so the Action is tested end to end on GitHub's machines without an API key.

## Built to survive a live demo

- **No single point of failure, and no bills.** FourEyes runs on free, card-free keys from Groq, Google Gemini
  and OpenRouter (free models only). Add one, two or all three. In **Auto** mode it uses them in that order and
  moves to the next the moment one is rate-limited, down or rejects the request, and tells you on screen.
  A free key with no billing attached can't charge you; the worst a limit does is slow a run down.
- **Public demo lock.** Code FourEyes runs shares the server with the app's API key, and a process-level
  sandbox can't completely hide that key from determined code on shared hosting. So when a deployment has its
  own key, it only runs the built-in examples and the ledgerkit demo repos, and says why. Your own code runs
  locally, in the GitHub Action, or on a deployment without a server key, where visitors bring their own keys.
  To opt out on a private deployment, set `FOUREYES_ALLOW_CUSTOM_CODE = "true"`.
- **Recorded runs.** `python -m bench.record_demos` saves real model replies for every demo into `recordings/`.
  The app then offers **Replay recorded run**: download, tests, ranking and verification still run live, and only
  the model replies are replayed, labelled with the model and date. That covers a provider outage or a rate limit
  mid-presentation.
- **Free-tier pacing.** Prompts are capped at about 3,500 tokens (lowest-value evidence is trimmed first, never the
  most suspicious file), the client paces calls to a tokens-per-minute budget (8,000 for Groq's free plan), and
  rate-limited calls are retried using the server's `retry-after` header.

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

### Agent ablation with a real model

With `groq:openai/gpt-oss-120b`, a strong 2026 model, every configuration fixed all 21 bugs on the visible
tests, and 20 of 21 on the hidden tests:

| Config | Plausible (visible tests) | Correct (hidden tests) |
|---|---|---|
| naive | 21/21 | 20/21 |
| evidence | 21/21 | 20/21 |
| foureyes | 21/21 | 20/21 |

What that means: for a model this strong, small single-file bugs are easy, so this benchmark can't separate the
configurations. FourEyes' value there is the guarantee: every accepted patch is verified and checked by the
guardrails, rather than trusted. The one miss (`top_words`) was a gap in the benchmark: its hidden test expected
alphabetical tie-breaking, which the code never stated. The function's docstring now states it (changed after
this run). With a small model, the picture changes. `groq:allam-2-7b` (7B parameters):

| Config | Plausible (visible tests) | Correct (hidden tests) | LLM calls per bug |
|---|---|---|---|
| naive | 3/21 | 3/21 | 1.0 |
| evidence | 5/21 | 5/21 | 1.0 |
| foureyes | 6/21 | 6/21 | 2.5 |

Evidence and the verify-and-retry loop double the small model's fix rate, at about 2.5 calls per bug. It's one run of
21 bugs, so individual cases vary between configurations; the direction is clear, the exact gap is not. Neither
model produced a patch that passed the visible tests but failed the hidden ones.

Configurations:

| Config | What the model gets |
|---|---|
| `naive` | code + tests, one answer (the "paste it into a chatbot" baseline) |
| `evidence` | + real test failures, lint findings and suspicious lines |
| `foureyes` | + verification, guardrails and up to 3 retries with feedback |

## Five ways to use it

**Web app**

```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # paste a free Groq key
streamlit run app.py
```

**Web app, repo mode:** the "Fix a GitHub repo" tab (see above).

**GitHub Action:** opens pull requests when tests fail (see above).

**Command line**

```bash
export GROQ_API_KEY=gsk_...
python -m foureyes path/to/pricing.py path/to/test_pricing.py --write --report audit.md
python -m foureyes --case vwap --report audit.md            # try a benchmark bug
python -m foureyes --repo https://github.com/thehaniyaakhtar/ledgerkit --patch fix.patch --report audit.md
```

Exit code is 0 when a verified fix is found, so it can gate a script or CI job.

**GitHub Actions**

- `CI` runs on every push: lint, 43 unit tests, benchmark integrity, the fault-localization benchmark, and a run of the GitHub Action itself against ledgerkit.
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
  repo_agent.py         the same loop across a repository, with investigation tools and targeted checks
  codemap.py            ast-based call graph: call chains and the CALLERS tool
  deps.py               opt-in, wheels-only, cached dependency installs
  pr.py                 opens a pull request with the verified patch (used by the Action)
  recordings.py         save and replay real model replies for demos
  guardrails.py         test-gaming, signature and rewrite-size checks
  report.py             audit trail (Markdown and JSON)
  ui.py                 HTML/CSS components for the app
  __main__.py           command-line interface
recordings/             recorded demo runs (create with python -m bench.record_demos)
bench/                  21 single-file cases, 3 repo cases, integrity check, evaluation harness, results
tests/                  unit tests (the LLM is faked, so no key needed)
.github/workflows/      CI (including an Action smoke test) and on-demand autofix
action.yml              the FourEyes GitHub Action
docs/                   deploy guide and architecture notes
```

## Limitations and next steps

- Python only. Next: Java via JaCoCo coverage, since the ranking and the agent are language-agnostic once
  per-test coverage exists.
- Wheels-only installs refuse packages that must be compiled. Next: a cached container image per repo.
- Test selection uses coverage from the original run. Next: re-collect coverage on the patched code for
  tests that newly reach changed lines.
- The pull request is opened by hand-triggered or CI-failure workflows. Next: post the agent's evidence as
  review comments on the exact lines.
- Small hand-made benchmarks. Next: evaluate on QuixBugs or a SWE-bench Lite subset.
