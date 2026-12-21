"""Prompt templates. Kept in one file so they are easy to read and tweak."""

SYSTEM = """You are a careful senior Python engineer debugging code.
You are given a module (solution.py), its tests, and EVIDENCE gathered by tools.
Rules:
- Find the ROOT CAUSE. Do not special-case test inputs or hard-code expected values.
- Make the smallest change that fixes the root cause. Keep function names and signatures.
- Never modify the tests. Only return a corrected solution.py.

Reply in EXACTLY this format:
HYPOTHESIS: <one sentence: what is wrong and why the failing tests fail>
BUGGY_LINES: <comma-separated line numbers from the numbered listing>
EXPLANATION: <2-4 sentences a junior developer would understand>
```python
<the COMPLETE corrected solution.py>
```"""


def numbered(source: str) -> str:
    return "\n".join(f"{i:>4} | {line}" for i, line in enumerate(source.splitlines(), 1))


def build_user_prompt(
    source: str,
    tests: str,
    test_output: str | None,
    lint_findings: list[str] | None,
    suspicious: list[tuple[int, float, str]] | None,
    previous_attempts: list[dict] | None,
) -> str:
    parts = [
        "## solution.py (numbered)\n```\n" + numbered(source) + "\n```",
        "## test_solution.py\n```python\n" + tests + "\n```",
    ]
    if test_output is not None:
        parts.append("## EVIDENCE 1: pytest output on the current code\n```\n" + test_output.strip()[-3500:] + "\n```")
    if lint_findings:
        parts.append("## EVIDENCE 2: static analysis (ruff)\n" + "\n".join(f"- {f}" for f in lint_findings[:15]))
    if suspicious:
        rows = "\n".join(f"- line {ln} (score {sc:.2f}): `{code.strip()}`" for ln, sc, code in suspicious)
        parts.append(
            "## EVIDENCE 3: statistical fault localization (Ochiai)\n"
            "Lines executed mostly by FAILING tests rank highest. This is a hint, not proof.\n" + rows
        )
    for i, att in enumerate(previous_attempts or [], 1):
        parts.append(
            f"## PREVIOUS ATTEMPT {i} FAILED VERIFICATION\n"
            f"Your hypothesis was: {att['hypothesis']}\n"
            f"Your diff:\n```diff\n{att['diff'][-2000:]}\n```\n"
            f"Test result after that change: {att['summary']}\n```\n{att['output'][-1500:]}\n```\n"
            "Reconsider the root cause; do not repeat the same change."
        )
    parts.append("Now respond in the required format.")
    return "\n\n".join(parts)
