"""Sanity-check the benchmark: each bug is real and each reference fix is correct.

    python -m bench.validate
"""

from bench.cases import CASES, fixed_source
from fixproof.sandbox import run_tests


def main() -> int:
    problems = 0
    for case in CASES:
        buggy = run_tests(case["buggy"], case["visible"], with_coverage=False)
        fixed = fixed_source(case)
        vis = run_tests(fixed, case["visible"], with_coverage=False)
        hid = run_tests(fixed, case["hidden"], with_coverage=False)
        ok = (not buggy.all_passed) and vis.all_passed and hid.all_passed
        problems += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {case['name']:<24} buggy: {buggy.summary():<34} "
              f"fixed: visible {vis.summary()}, hidden {hid.summary()}")
        if not ok:
            print(vis.output[-800:], hid.output[-800:])
    print(f"\n{len(CASES) - problems}/{len(CASES)} cases valid")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
