"""Repository-level benchmark: planted bugs in the public ledgerkit demo repo.

Each case is a branch whose bug sits at a known file:line. The full suite on that branch
is the visible check; `fixed_by` is the one-line change a correct fix must contain.
"""

REPO_CASES = [
    {"name": "daycount-act365f (cross-file)", "url": "https://github.com/thehaniyaakhtar/ledgerkit",
     "bug": ("ledgerkit/daycount.py", 21), "fixed_by": "days / 365"},
    {"name": "fx-cross-rate", "url": "https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/fx-cross-rate",
     "bug": ("ledgerkit/fx.py", 10), "fixed_by": "amount / rates[from_ccy]"},
    {"name": "var-off-by-one", "url": "https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/var-off-by-one",
     "bug": ("ledgerkit/risk.py", 16), "fixed_by": "ordered[k - 1]"},
]
