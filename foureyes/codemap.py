"""A small static code map built with `ast`: functions, where they live, and who calls whom.

Used to give the model the *call chain* around a suspicious line (so it can follow a
bug from a failing test to its cause), and to answer the agent's CALLERS tool.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Func:
    name: str          # short name, e.g. "year_fraction"
    qualname: str      # e.g. "Bond.price" or "year_fraction"
    file: str
    start: int
    end: int
    calls: set[str] = field(default_factory=set)  # short names this function calls


@dataclass
class CodeMap:
    funcs: list[Func]

    def enclosing(self, file: str, line: int) -> Func | None:
        best = None
        for f in self.funcs:
            if f.file == file and f.start <= line <= f.end and (best is None or f.start >= best.start):
                best = f  # innermost
        return best

    def callers(self, name: str) -> list[Func]:
        return [f for f in self.funcs if name in f.calls and f.name != name]

    def callees(self, func: Func) -> list[Func]:
        return [f for f in self.funcs if f.name in func.calls and f is not func]


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def build(root: Path, files: list[str]) -> CodeMap:
    funcs: list[Func] = []
    for rel in files:
        try:
            tree = ast.parse((root / rel).read_text(errors="ignore"))
        except SyntaxError:
            continue

        def visit(node: ast.AST, prefix: str, rel: str = rel) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    calls = {n for c in ast.walk(child) if isinstance(c, ast.Call) and (n := _call_name(c))}
                    funcs.append(Func(child.name, prefix + child.name, rel, child.lineno,
                                      child.end_lineno or child.lineno, calls))
                    visit(child, prefix + child.name + ".")
                elif isinstance(child, ast.ClassDef):
                    visit(child, prefix + child.name + ".")

        visit(tree, "")
    return CodeMap(funcs)


def _label(f: Func) -> str:
    return f"{Path(f.file).stem}.{f.qualname}"


def _is_test(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") or name.endswith("_test.py") or "tests" in Path(path).parts


def _paths_up(cmap: CodeMap, fn: Func, depth: int, seen: frozenset) -> list[list[str]]:
    callers = [c for c in cmap.callers(fn.name) if c.qualname not in seen]
    tests: dict[str, int] = {}
    for c in callers:
        if _is_test(c.file):
            tests[Path(c.file).name] = tests.get(Path(c.file).name, 0) + 1
    paths = [[f"{file} ({n} test{'s' * (n != 1)})"] for file, n in sorted(tests.items())]
    if depth < 3:
        for src in [c for c in callers if not _is_test(c.file)][:2]:
            paths += [p + [_label(src)] for p in _paths_up(cmap, src, depth + 1, seen | {src.qualname})]
    return paths or [[]]


def call_chains(cmap: CodeMap, suspicious: list[tuple[str, int]], limit: int = 5) -> list[str]:
    """Readable chains from tests to suspicious code, e.g.
    test_bonds.py (2 tests) -> bonds.accrued_interest -> daycount.year_fraction (line 21)."""
    out: list[str] = []
    seen: set[str] = set()
    for file, line in suspicious:
        fn = cmap.enclosing(file, line)
        if fn is None or fn.qualname in seen:
            continue
        seen.add(fn.qualname)
        for path in _paths_up(cmap, fn, 0, frozenset({fn.qualname}))[:3]:
            out.append(" -> ".join([*path, f"{_label(fn)} (line {line})"]))
            if len(out) == limit:
                return out
    return out
