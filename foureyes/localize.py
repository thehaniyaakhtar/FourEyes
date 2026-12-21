"""Spectrum-based fault localization (SBFL).

Idea: a line that is executed by many FAILING tests and few PASSING tests is
suspicious. For every line we count

    ef = failing tests that executed the line
    ep = passing tests that executed the line
    nf = failing tests that did NOT execute it
    np = passing tests that did NOT execute it

and turn those four counts into a score. Several formulas exist in the
research literature; we implement three and compare them in the benchmark.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class LineScore:
    line: int
    score: float
    ef: int
    ep: int


def ochiai(ef: int, ep: int, nf: int, np_: int) -> float:
    denom = math.sqrt((ef + nf) * (ef + ep))
    return ef / denom if denom else 0.0


def tarantula(ef: int, ep: int, nf: int, np_: int) -> float:
    total_f, total_p = ef + nf, ep + np_
    fail_ratio = ef / total_f if total_f else 0.0
    pass_ratio = ep / total_p if total_p else 0.0
    denom = fail_ratio + pass_ratio
    return fail_ratio / denom if denom else 0.0


def dstar(ef: int, ep: int, nf: int, np_: int, star: int = 2) -> float:
    denom = ep + nf
    if denom == 0:
        return float(ef ** star) if ef else 0.0
    return (ef ** star) / denom


FORMULAS = {"ochiai": ochiai, "tarantula": tarantula, "dstar": dstar}


def rank_lines(
    coverage: dict[int, list[str]],
    passed: list[str],
    failed: list[str],
    formula: str = "ochiai",
) -> list[LineScore]:
    """Return lines sorted from most to least suspicious."""
    fn = FORMULAS[formula]
    passed_set, failed_set = set(passed), set(failed)
    total_f, total_p = len(failed_set), len(passed_set)
    scores: list[LineScore] = []
    for line, tests in coverage.items():
        t = set(tests)
        ef = len(t & failed_set)
        ep = len(t & passed_set)
        scores.append(LineScore(line, fn(ef, ep, total_f - ef, total_p - ep), ef, ep))
    # Ties broken by line number so results are deterministic.
    scores.sort(key=lambda s: (-s.score, s.line))
    return scores


def rank_of(target_lines: list[int], ranking: list[LineScore]) -> int | None:
    """1-based position of the first truly-buggy line in the ranking.

    Uses the pessimistic convention for ties (a tied line counts as ranked
    *after* all lines with the same score), which is standard in SBFL papers.
    """
    targets = set(target_lines)
    for idx, s in enumerate(ranking):
        if s.line in targets:
            same = sum(1 for r in ranking if r.score == s.score)
            higher = sum(1 for r in ranking if r.score > s.score)
            return higher + same if same > 1 else idx + 1
    return None
