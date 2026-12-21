# FourEyes architecture

## The idea
In banking, the **four-eyes (maker–checker) principle** says the person who makes a change can't be the
one who approves it. FourEyes applies it to AI-written code:

| Role | Who | Responsibility |
|---|---|---|
| Maker | the LLM | diagnose the bug, state a hypothesis, propose a patch |
| Checker | tests + guardrails | accept the patch only if every test passes and no guardrail fires |
| Approver | a human | review the audit report and decide whether to merge |

## Pipeline

**1. Sandboxed test run** (`foureyes/sandbox.py`)
Writes the code to `solution.py` and the tests to `test_solution.py` in a fresh temp folder, then
runs `pytest` under `coverage.py` in a *separate process*. Safety limits: 15 s wall clock, 8 s CPU,
512 MB memory, and an **empty environment**, so even malicious code can't read the API key
(there's a unit test proving this). Coverage uses *dynamic contexts*, which record **which test**
executed each line. That's the data step 3 needs.

**2. Static analysis** (`foureyes/static.py`)
`ruff` with bug-finding rules (pyflakes, bugbear). It's free and instant, and catches things like
typos (`gros` instead of `gross`) or a variable that's computed and never used. That last one is
exactly the clue in the VWAP bug.

**3. Spectrum-based fault localization** (`foureyes/localize.py`)
For each line, count `ef` = failing tests that ran it and `ep` = passing tests that ran it.
**Ochiai** score = `ef / sqrt(total_failing × (ef + ep))`. A line run only by failing tests scores 1.0;
a line run only by passing tests scores 0. It comes from software-engineering research and is
borrowed from a similarity coefficient in biology. I tried three formulas and Ochiai won on my
benchmark, which is why it's the default.

**4. LLM hypothesis + patch** (`foureyes/prompts.py`, `foureyes/agent.py`)
The model gets numbered code, the tests, and the three kinds of evidence. It must answer in a strict
format: `HYPOTHESIS`, `BUGGY_LINES`, `EXPLANATION`, then the full corrected file. Rules in the
prompt: find the root cause, minimal change, never special-case the test inputs, never edit tests.
I ask for the full file rather than a diff, because small models often produce diffs that don't
apply; I compute the diff myself with `difflib`.

**5. Verify and retry** (`foureyes/agent.py`)
The patched file is run against the tests. If everything passes, it's accepted. If not, the next
prompt includes the previous hypothesis, the rejected diff, and the new test output, with
"don't repeat this change". Up to 3 attempts by default.

**5b. Guardrails** (`foureyes/guardrails.py`)
Tests passing isn't enough. A model can make tests pass by hard-coding the expected answer
(`if trades == [(10, 100), (20, 300)]: return 17.5`). The guardrails parse the code with Python's
`ast` module and reject a patch that (a) introduces constants copied from the test assertions or
(b) removes or changes a function's signature. Large rewrites are flagged for review but allowed.
A rejection goes back to the model like a failing test. All 21 reference fixes pass the guardrails,
so they don't block legitimate fixes (there's a unit test for that).

**5c. Audit report** (`foureyes/report.py`)
Each run can be downloaded as Markdown or JSON: a run ID (hash of the inputs), timestamp, model,
the evidence, every hypothesis and diff, verification and guardrail results, and a decision that
always ends with "requires human approval before merge". In a bank, an automated change with no
record of why it was made, and no human sign-off, wouldn't get through change management.

**5d. Three entry points**
The same `debug()` generator powers the web app, the CLI (`python -m foureyes`, exit code 0 on a
verified fix, so it can gate scripts) and the GitHub Actions `Autofix` workflow. That's the
"end-to-end" story: one engine, used interactively, from a terminal, and in CI.

**6. Evaluation** (`bench/`)
21 bugs: off-by-one, boundary conditions, mutable default arguments, late-binding closures,
aliasing, swallowed exceptions, an infinite loop, operator precedence and so on, mostly in finance
functions. Each has **visible tests** (the agent sees them) and **hidden tests** (only used for scoring).
- *Plausible* = passes visible tests. *Correct* = also passes hidden tests.
- The gap between them measures **overfitting to the tests**, a known problem in automated program repair.
- `bench/validate.py` checks the benchmark itself: every bug really fails, every reference fix really passes.

Ablation configs: `naive` (just code + tests, one shot), `evidence` (+ tool evidence),
`foureyes` (+ verification loop). This shows *which component* earns its keep.


## Repo mode (`foureyes/repo.py`, `foureyes/repo_agent.py`)

1. **Fetch safely.** Only `https://github.com/owner/repo[/tree/branch]` links are accepted. The tarball is
   downloaded with a 2 MB cap and extracted with Python's `data` filter, which rejects absolute paths,
   `..` and links.
2. **Refuse early, clearly.** The scanner counts Python files (max 150), checks that pytest tests exist,
   and parses every import with `ast`. Anything outside the standard library or the repo itself is named
   and the run stops. Dependencies are never installed, so runs take seconds and no install scripts execute.
3. **Run the whole suite** on a throwaway copy, with the same empty environment and CPU/memory limits as
   the single-file sandbox, plus a 60 s wall clock. Coverage records which test ran which line in every file.
   pytest and coverage name tests differently (`tests.test_bonds.test_x` vs `test_bonds.test_x`), so the
   two are matched on their longest shared dotted suffix.
4. **Rank across files.** Ochiai scores every executed line in every non-test file. The top 3 files by
   their best line are sent to the model, with the failing test files as read-only context.
5. **Multi-file patches.** The model returns `FILE: path` blocks holding complete files. Guardrails reject
   edits to test files and to files the model wasn't shown, before anything runs.
6. **Verify on a fresh copy.** The patch is applied to a new copy, and the full suite must pass. The original
   download is never modified. The result is a unified diff with `a/` and `b/` prefixes, so `git apply` works
   (a unit test applies it with real git).

## Upgrades to repo mode

- **Investigation tools.** Between replies the model can request one action: `OPEN path`, `SEARCH text`,
  `CALLERS name` (from an `ast` call graph) or `RUN node-id` (a single test in the sandbox). Results are fed
  back as observations; the budget is 2 actions per attempt by default (`--explore N`). Prompts are capped at about 14,000 characters (lowest-value evidence is trimmed first, never the most suspicious file) and the client paces calls to a tokens-per-minute budget (8,000 for Groq's free plan, override with `FOUREYES_TPM`). Files it opens join the set it may edit.
- **Call chains.** `codemap.py` walks callers upward from each suspicious function, so the prompt says, for
  example, `test_bonds.py (2 tests) -> bonds.accrued_interest -> daycount.year_fraction (line 21)`.
- **Targeted-first verification.** pytest's JUnit report (xunit1) includes each test's file, so FourEyes
  rebuilds runnable node ids. A patch first runs the previously failing tests plus every test whose coverage
  touched a changed line; only if those pass does the full suite run.
- **Wheels-only dependencies.** Requirements come from `requirements.txt` / `pyproject.toml`, or from imports
  mapped to package names. They're sanitised (plain names and version specifiers only), capped at 8, installed
  with `uv pip install --only-binary :all: --target <cache>` in an environment with no secrets, and cached
  by a hash of the requirement list.
- **GitHub Action.** `action.yml` runs the CLI with `--allow-installed` (trust the workflow's own installs),
  then `foureyes/pr.py` creates a branch, applies the patch, commits as `foureyes[bot]`, pushes and opens a PR
  with the audit report. A `replay` provider plays back recorded replies so CI can test the whole Action
  without a key.

## Provider fallback

`FallbackModel` wraps one client per configured provider (Groq, then Gemini, then OpenRouter's free router).
Each client retries only once, so a rate limit, outage, bad key or retired model triggers an immediate switch
to the next provider, which then stays active. Only if every provider fails does it pause 20 s and go round
once more, then raise a clear error. Ordinary bugs are never swallowed: only provider-side errors switch.

## Security model

| Threat | Mitigation | Remaining risk |
|---|---|---|
| Code reads the API key from its environment | Child processes get an empty environment | none for env vars |
| Code reads the key from the parent process or secrets file (same OS user) | Public demo lock: a deployment that holds a key only runs trusted examples | a private deployment with custom code allowed is only as safe as the host |
| Runaway code | CPU, memory and wall-clock limits per run | none known |
| Malicious archives | `tarfile` `data` filter, links/devices dropped, size cap | none known |
| Malicious dependencies | Off by default; wheels only (no install scripts), sanitised names, cap of 8 | wheel code still runs during tests |
| Patch that cheats | Guardrails plus full-suite verification; human merges | subtle wrong-but-passing fixes, which the hidden-test benchmark measures |

The production answer is a per-run container or microVM (gVisor, Firecracker) with no network and no secrets mounted.

## Design principles
- **Evaluation-first:** held-out (hidden) tests, ablations, three localization formulas compared with
  standard metrics (top-k, EXAM score).
- **Classical + LLM:** a statistical model (SBFL) gives a cheap prior; the LLM does semantic reasoning.
  Each is measured separately.
- **Agentic loop with a ground-truth verifier:** the tests are the reward signal. That's the same idea
  behind how code models are trained and evaluated (e.g. pass@k, SWE-bench).
- **Model-agnostic:** any OpenAI-compatible provider, swapped by config.
- **Say no clearly:** repo mode publishes its limits and stops with a specific reason (too big, needs
  numpy, no tests) rather than failing slowly or silently.

