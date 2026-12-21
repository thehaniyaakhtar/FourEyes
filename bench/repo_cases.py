"""Repository-level benchmark: planted bugs in the public ledgerkit demo repo.

Each case is a branch whose bug sits at a known file:line. The repo's own suite is what the
agent sees and must pass. `hidden` tests are added only when scoring, so a patch counts as
correct only if it also passes checks the agent never saw. `fix` is the reference fix,
used to validate the hidden tests.
"""

HIDDEN_DAYCOUNT = """from datetime import date

from ledgerkit.bonds import accrued_interest
from ledgerkit.daycount import year_fraction


def test_act365f_full_year_is_one():
    assert year_fraction(date(2026, 1, 1), date(2027, 1, 1), "ACT/365F") == 1.0


def test_act365f_accrued_ten_days():
    assert accrued_interest(365_000, 0.10, date(2026, 1, 1), date(2026, 1, 11)) == 1000.0


def test_act360_unchanged():
    assert year_fraction(date(2026, 1, 1), date(2026, 1, 31), "ACT/360") == 30 / 360
"""

HIDDEN_FX = """from ledgerkit.fx import convert, cross_rate

RATES = {"EUR": 0.92, "GBP": 0.79, "INR": 83.0, "JPY": 150.0}


def test_jpy_to_usd():
    assert convert(150, "JPY", "USD", RATES) == 1.0


def test_inr_to_eur():
    assert convert(83, "INR", "EUR", RATES) == 0.92


def test_cross_rate_gbp_eur():
    assert cross_rate("GBP", "EUR", RATES) == round(0.92 / 0.79, 6)
"""

HIDDEN_VAR = """from ledgerkit.risk import historical_var


def test_var_small_sample_uses_worst_return():
    assert historical_var([i / 100 for i in range(-10, 10)], 0.95) == 0.1


def test_var_90_small_sample():
    assert historical_var([i / 100 for i in range(-10, 10)], 0.90) == 0.09


def test_var_90_on_100_returns():
    assert historical_var([i / 1000 for i in range(-50, 50)], 0.90) == 0.041
"""

REPO_CASES = [
    {"name": "daycount-act365f (cross-file)", "url": "https://github.com/thehaniyaakhtar/ledgerkit",
     "bug": ("ledgerkit/daycount.py", 21), "fix": ("days / 360\n    if convention == \"30/360\"",
                                                    "days / 365\n    if convention == \"30/360\""),
     "hidden": HIDDEN_DAYCOUNT},
    {"name": "fx-cross-rate", "url": "https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/fx-cross-rate",
     "bug": ("ledgerkit/fx.py", 10), "fix": ("amount * rates[from_ccy]", "amount / rates[from_ccy]"),
     "hidden": HIDDEN_FX},
    {"name": "var-off-by-one", "url": "https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/var-off-by-one",
     "bug": ("ledgerkit/risk.py", 16), "fix": ("-ordered[k]", "-ordered[k - 1]"), "hidden": HIDDEN_VAR},
]
HIDDEN_PATH = "tests/test_hidden_foureyes.py"
