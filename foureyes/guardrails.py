"""Guardrails: checks a patch must pass *in addition to* the tests.

Passing tests is necessary but not sufficient. A model can make tests pass by
hard-coding the expected answers or by changing a function's signature. These
checks catch the common cases and turn them into feedback for the next attempt.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

TRIVIAL = {0, 1, -1, 2, None, ""}  # 0.0 == 0 and 1.0 == 1 in a set


@dataclass
class Flag:
    kind: str       # "test-gaming" | "signature-changed" | "large-rewrite"
    blocking: bool  # blocking flags reject the patch
    detail: str

    def __str__(self) -> str:
        return f"{self.kind}: {self.detail}"


def _literals(node: ast.AST) -> set:
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float, str)) \
                and not isinstance(n.value, bool):
            out.add(n.value)
    return out


def _assert_literals(tests: str) -> set:
    try:
        tree = ast.parse(tests)
    except SyntaxError:
        return set()
    found = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assert):
            found |= _literals(n.test)
    return {v for v in found if v not in TRIVIAL and not (isinstance(v, str) and len(v) < 2)}


def _signatures(source: str) -> dict[str, tuple[str, ...]]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    sigs = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = n.args
            sigs[n.name] = tuple(x.arg for x in a.posonlyargs + a.args + a.kwonlyargs)
    return sigs


def check_patch(original: str, patched: str, tests: str, changed_line_count: int = 0) -> list[Flag]:
    flags: list[Flag] = []

    # 1. Test-gaming: expected values from the tests newly hard-coded in the code.
    try:
        before, after = _literals(ast.parse(original)), _literals(ast.parse(patched))
    except SyntaxError:
        return [Flag("syntax-error", True, "patched code does not parse")]
    leaked = sorted(map(repr, (after - before) & _assert_literals(tests)))
    if leaked:
        flags.append(Flag("test-gaming", True,
                          f"patch introduces values copied from test assertions: {', '.join(leaked)}"))

    # 2. Public API must not change (callers elsewhere would break).
    old_sigs, new_sigs = _signatures(original), _signatures(patched)
    for name, params in old_sigs.items():
        if name not in new_sigs:
            flags.append(Flag("signature-changed", True, f"function `{name}` was removed or renamed"))
        elif new_sigs[name][: len(params)] != params:
            flags.append(Flag("signature-changed", True,
                              f"`{name}{params}` became `{name}{new_sigs[name]}`"))

    # 3. Large rewrites are allowed but flagged for human review.
    total = max(len(original.splitlines()), 1)
    if changed_line_count / total > 0.5 and total > 6:
        flags.append(Flag("large-rewrite", False,
                          f"{changed_line_count} of {total} lines changed; review carefully"))
    return flags
