"""FourEyes benchmark: small, realistic, mostly finance-flavoured Python bugs.

Each case has
  buggy    - the code the agent receives
  patch    - (old, new): the reference fix, applied as buggy.replace(old, new)
  visible  - tests the agent can see and run
  hidden   - extra tests the agent NEVER sees; used only for scoring. A fix
             that passes visible tests but fails hidden ones is "plausible
             but wrong" (e.g. it special-cased the test inputs).
"""

from __future__ import annotations

CASES: list[dict] = [
    {
        "name": "moving_average",
        "category": "off-by-one",
        "buggy": '''def moving_average(prices, window):
    if window <= 0:
        raise ValueError("window must be positive")
    result = []
    for i in range(len(prices) - window):
        chunk = prices[i:i + window]
        result.append(sum(chunk) / window)
    return result
''',
        "patch": ("range(len(prices) - window)", "range(len(prices) - window + 1)"),
        "visible": '''import pytest
from solution import moving_average

def test_basic_window():
    assert moving_average([1, 2, 3, 4], 2) == [1.5, 2.5, 3.5]

def test_invalid_window():
    with pytest.raises(ValueError):
        moving_average([1, 2], 0)
''',
        "hidden": '''from solution import moving_average

def test_window_equals_length():
    assert moving_average([10, 10, 10], 3) == [10.0]

def test_window_one():
    assert moving_average([4, 8], 1) == [4.0, 8.0]
''',
    },
    {
        "name": "compound_interest",
        "category": "wrong-variable",
        "buggy": '''def compound(principal, annual_rate, years, periods_per_year=12):
    rate = annual_rate / periods_per_year
    n = years * periods_per_year
    return round(principal * (1 + rate) ** years, 2)
''',
        "patch": ("(1 + rate) ** years", "(1 + rate) ** n"),
        "visible": '''from solution import compound

def test_annual_compounding():
    assert compound(1000, 0.12, 1, 1) == 1120.0

def test_monthly_compounding():
    assert compound(1000, 0.12, 1, 12) == 1126.83
''',
        "hidden": '''from solution import compound

def test_quarterly_two_years():
    assert compound(500, 0.06, 2, 4) == 563.25

def test_zero_rate():
    assert compound(800, 0.0, 5) == 800.0
''',
    },
    {
        "name": "max_drawdown",
        "category": "wrong-operator",
        "buggy": '''def max_drawdown(values):
    if not values:
        return 0.0
    peak = values[0]
    worst = 0.0
    for v in values:
        if v > peak:
            peak = v
        drawdown = (peak - v) / peak
        worst = min(worst, drawdown)
    return worst
''',
        "patch": ("worst = min(worst, drawdown)", "worst = max(worst, drawdown)"),
        "visible": '''from solution import max_drawdown

def test_rising_has_no_drawdown():
    assert max_drawdown([1, 2, 3]) == 0.0

def test_drawdown_from_peak():
    assert max_drawdown([100, 120, 90, 130]) == 0.25
''',
        "hidden": '''from solution import max_drawdown

def test_deep_drawdown():
    assert max_drawdown([100, 50, 100, 25]) == 0.75

def test_empty():
    assert max_drawdown([]) == 0.0
''',
    },
    {
        "name": "lots_mutable_default",
        "category": "mutable-default",
        "buggy": '''def add_lot(qty, price, lots=[]):
    lots.append((qty, price))
    return lots


def total_cost(lots):
    return sum(q * p for q, p in lots)
''',
        "patch": (
            "def add_lot(qty, price, lots=[]):\n",
            "def add_lot(qty, price, lots=None):\n    if lots is None:\n        lots = []\n",
        ),
        "visible": '''from solution import add_lot, total_cost

def test_first_lot():
    assert add_lot(10, 5.0) == [(10, 5.0)]

def test_calls_are_independent():
    assert add_lot(2, 2.0) == [(2, 2.0)]

def test_total_cost():
    assert total_cost([(2, 3.0), (1, 4.0)]) == 10.0
''',
        "hidden": '''from solution import add_lot

def test_existing_list_is_extended():
    assert add_lot(3, 1.0, [(1, 1.0)]) == [(1, 1.0), (3, 1.0)]

def test_fresh_after_explicit():
    add_lot(1, 1.0, [])
    assert add_lot(7, 7.0) == [(7, 7.0)]
    assert add_lot(8, 8.0) == [(8, 8.0)]
''',
    },
    {
        "name": "business_day",
        "category": "boundary",
        "buggy": '''def is_business_day(d, holidays=()):
    if d.weekday() > 5:
        return False
    return d not in holidays
''',
        "patch": ("d.weekday() > 5", "d.weekday() >= 5"),
        "visible": '''import datetime as dt
from solution import is_business_day

def test_monday():
    assert is_business_day(dt.date(2026, 12, 21)) is True

def test_sunday():
    assert is_business_day(dt.date(2026, 12, 20)) is False

def test_saturday():
    assert is_business_day(dt.date(2026, 12, 19)) is False
''',
        "hidden": '''import datetime as dt
from solution import is_business_day

def test_another_saturday():
    assert is_business_day(dt.date(2027, 1, 2)) is False

def test_holiday_friday():
    d = dt.date(2026, 12, 25)
    assert is_business_day(d, holidays={d}) is False
''',
    },
    {
        "name": "trading_fee_tiers",
        "category": "boundary",
        "buggy": '''def trading_fee(amount):
    """0.5% under 10,000; 0.3% from 10,000 up to (not incl.) 100,000; 0.1% from 100,000."""
    if amount < 0:
        raise ValueError("amount must be non-negative")
    if amount < 10_000:
        rate = 0.005
    elif amount <= 100_000:
        rate = 0.003
    else:
        rate = 0.001
    return round(amount * rate, 2)
''',
        "patch": ("elif amount <= 100_000:", "elif amount < 100_000:"),
        "visible": '''from solution import trading_fee

def test_small():
    assert trading_fee(5000) == 25.0

def test_mid():
    assert trading_fee(50000) == 150.0

def test_top_tier_starts_at_100k():
    assert trading_fee(100000) == 100.0
''',
        "hidden": '''from solution import trading_fee

def test_mid_tier_starts_at_10k():
    assert trading_fee(10000) == 30.0

def test_large():
    assert trading_fee(250000) == 250.0
''',
    },
    {
        "name": "binary_search_hang",
        "category": "infinite-loop",
        "buggy": '''def find_index(sorted_items, target):
    lo, hi = 0, len(sorted_items) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if sorted_items[mid] == target:
            return mid
        if sorted_items[mid] < target:
            lo = mid + 1
        else:
            hi = mid
    return -1
''',
        "patch": ("            hi = mid\n", "            hi = mid - 1\n"),
        "visible": '''from solution import find_index

def test_found():
    assert find_index([1, 3, 5, 7], 5) == 2

def test_missing():
    assert find_index([1, 3, 5, 7], 4) == -1
''',
        "hidden": '''from solution import find_index

def test_first_and_last():
    assert find_index([2, 4, 6], 2) == 0
    assert find_index([2, 4, 6], 6) == 2

def test_empty_and_below_range():
    assert find_index([], 1) == -1
    assert find_index([5, 6], 1) == -1
''',
    },
    {
        "name": "top_words",
        "category": "wrong-sort",
        "buggy": '''def top_words(text, n):
    """The n most frequent words (case-insensitive, punctuation stripped); ties in alphabetical order."""
    counts = {}
    for word in text.split():
        word = word.strip(".,!?;:").lower()
        if word:
            counts[word] = counts.get(word, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: kv[1])
    return [w for w, _ in ranked[:n]]
''',
        "patch": ("key=lambda kv: kv[1])", "key=lambda kv: (-kv[1], kv[0]))"),
        "visible": '''from solution import top_words

def test_empty():
    assert top_words("", 3) == []

def test_most_common_first():
    assert top_words("a b a c a b", 2) == ["a", "b"]
''',
        "hidden": '''from solution import top_words

def test_case_and_punctuation():
    assert top_words("Hi, hi! HI bye", 1) == ["hi"]

def test_ties_alphabetical():
    assert top_words("z y x z y x q", 3) == ["x", "y", "z"]
''',
    },
    {
        "name": "flatten",
        "category": "wrong-method",
        "buggy": '''def flatten(items):
    out = []
    for item in items:
        if isinstance(item, list):
            out.append(flatten(item))
        else:
            out.append(item)
    return out
''',
        "patch": ("out.append(flatten(item))", "out.extend(flatten(item))"),
        "visible": '''from solution import flatten

def test_already_flat():
    assert flatten([1, 2, 3]) == [1, 2, 3]

def test_one_level():
    assert flatten([1, [2, 3]]) == [1, 2, 3]
''',
        "hidden": '''from solution import flatten

def test_deep_and_empty():
    assert flatten([[[]], [1, [2, [3]]]]) == [1, 2, 3]
''',
    },
    {
        "name": "parse_amount",
        "category": "logic",
        "buggy": '''def parse_amount(text):
    """'$1,234.50' -> 1234.5 ; '(200.00)' -> -200.0 (accounting negative)."""
    text = text.strip().replace("$", "").replace(",", "")
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    value = float(text)
    return value if negative else value
''',
        "patch": ("return value if negative else value", "return -value if negative else value"),
        "visible": '''from solution import parse_amount

def test_dollars_with_commas():
    assert parse_amount("$1,234.50") == 1234.5

def test_parentheses_mean_negative():
    assert parse_amount("(200.00)") == -200.0
''',
        "hidden": '''from solution import parse_amount

def test_negative_with_symbol():
    assert parse_amount(" ($1,000) ") == -1000.0

def test_plain():
    assert parse_amount("42") == 42.0
''',
    },
    {
        "name": "late_binding_closure",
        "category": "closure",
        "buggy": '''def make_multipliers(n):
    return [lambda x: x * i for i in range(n)]
''',
        "patch": ("lambda x: x * i", "lambda x, i=i: x * i"),
        "visible": '''from solution import make_multipliers

def test_count():
    assert len(make_multipliers(3)) == 3

def test_each_multiplier_is_different():
    assert [f(10) for f in make_multipliers(3)] == [0, 10, 20]
''',
        "hidden": '''from solution import make_multipliers

def test_four():
    assert [f(2) for f in make_multipliers(4)] == [0, 2, 4, 6]
''',
    },
    {
        "name": "dedupe_missing_add",
        "category": "missing-statement",
        "buggy": '''def dedupe(items):
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            result.append(item)
    return result
''',
        "patch": ("            result.append(item)\n", "            seen.add(item)\n            result.append(item)\n"),
        "visible": '''from solution import dedupe

def test_no_duplicates():
    assert dedupe([1, 2, 3]) == [1, 2, 3]

def test_removes_duplicates():
    assert dedupe([1, 1, 2]) == [1, 2]
''',
        "hidden": '''from solution import dedupe

def test_keeps_first_occurrence_order():
    assert dedupe(["b", "a", "b", "c", "a"]) == ["b", "a", "c"]
''',
    },
    {
        "name": "portfolio_weights",
        "category": "wrong-variable",
        "buggy": '''def weights(holdings):
    """holdings: {ticker: market_value}. Returns {ticker: fraction of total}."""
    total = sum(holdings.values())
    if total == 0:
        return {t: 0.0 for t in holdings}
    return {t: round(v / len(holdings), 4) for t, v in holdings.items()}
''',
        "patch": ("v / len(holdings)", "v / total"),
        "visible": '''from solution import weights

def test_zero_total():
    assert weights({"A": 0}) == {"A": 0.0}

def test_equal_split():
    assert weights({"A": 50, "B": 50}) == {"A": 0.5, "B": 0.5}
''',
        "hidden": '''from solution import weights

def test_unequal():
    assert weights({"A": 1, "B": 3}) == {"A": 0.25, "B": 0.75}
''',
    },
    {
        "name": "loan_payment",
        "category": "operator-precedence",
        "buggy": '''def monthly_payment(principal, annual_rate, years):
    n = years * 12
    if annual_rate == 0:
        return round(principal / n, 2)
    r = annual_rate / 12
    return round(principal * r / 1 - (1 + r) ** -n, 2)
''',
        "patch": ("principal * r / 1 - (1 + r) ** -n", "principal * r / (1 - (1 + r) ** -n)"),
        "visible": '''from solution import monthly_payment

def test_zero_rate():
    assert monthly_payment(12000, 0, 1) == 1000.0

def test_thirty_year_mortgage():
    assert monthly_payment(100000, 0.06, 30) == 599.55
''',
        "hidden": '''from solution import monthly_payment

def test_car_loan():
    assert monthly_payment(20000, 0.05, 5) == 377.42
''',
    },
    {
        "name": "fill_missing_falsy",
        "category": "truthiness",
        "buggy": '''def fill_missing(values, default):
    """Replace None entries with default. Zero is a valid value!"""
    return [default if not v else v for v in values]
''',
        "patch": ("default if not v else v", "default if v is None else v"),
        "visible": '''from solution import fill_missing

def test_fills_none():
    assert fill_missing([None, 1], 9) == [9, 1]

def test_keeps_zero():
    assert fill_missing([0, None], 9) == [0, 9]
''',
        "hidden": '''from solution import fill_missing

def test_keeps_zero_float_and_empty_string():
    assert fill_missing([0.0, None, "", 5], -1) == [0.0, -1, "", 5]
''',
    },
    {
        "name": "shallow_copy",
        "category": "aliasing",
        "buggy": '''def with_bonus(employees, bonus):
    """Return NEW records with bonus added; must not modify the input."""
    updated = list(employees)
    for emp in updated:
        emp["salary"] += bonus
    return updated
''',
        "patch": ("updated = list(employees)", "updated = [dict(e) for e in employees]"),
        "visible": '''from solution import with_bonus

def test_bonus_applied():
    out = with_bonus([{"name": "a", "salary": 100}], 10)
    assert out[0]["salary"] == 110

def test_input_not_modified():
    staff = [{"name": "a", "salary": 100}]
    with_bonus(staff, 10)
    assert staff[0]["salary"] == 100
''',
        "hidden": '''from solution import with_bonus

def test_repeated_calls_independent():
    staff = [{"name": "b", "salary": 50}]
    assert with_bonus(staff, 5)[0]["salary"] == 55
    assert with_bonus(staff, 5)[0]["salary"] == 55
''',
    },
    {
        "name": "safe_ratio_swallow",
        "category": "exception-handling",
        "buggy": '''def safe_ratio(a, b):
    """a / b, or None when b is zero. Any other error must propagate."""
    try:
        return a / b
    except Exception:
        return 0.0
''',
        "patch": ("    except Exception:\n        return 0.0\n", "    except ZeroDivisionError:\n        return None\n"),
        "visible": '''import pytest
from solution import safe_ratio

def test_normal():
    assert safe_ratio(6, 3) == 2

def test_divide_by_zero_is_none():
    assert safe_ratio(1, 0) is None

def test_type_error_propagates():
    with pytest.raises(TypeError):
        safe_ratio("a", 1)
''',
        "hidden": '''from solution import safe_ratio

def test_zero_numerator():
    assert safe_ratio(0, 5) == 0
''',
    },
    {
        "name": "dict_mutation",
        "category": "iteration",
        "buggy": '''def remove_flat_positions(positions):
    """Drop tickers whose quantity is 0. Modifies and returns the dict."""
    for ticker in positions:
        if positions[ticker] == 0:
            del positions[ticker]
    return positions
''',
        "patch": ("for ticker in positions:", "for ticker in list(positions):"),
        "visible": '''from solution import remove_flat_positions

def test_nothing_to_remove():
    assert remove_flat_positions({"A": 1}) == {"A": 1}

def test_removes_zero():
    assert remove_flat_positions({"A": 0, "B": 2}) == {"B": 2}
''',
        "hidden": '''from solution import remove_flat_positions

def test_all_zero():
    assert remove_flat_positions({"A": 0, "B": 0}) == {}
''',
    },
    {
        "name": "vwap",
        "category": "wrong-variable",
        "buggy": '''def vwap(trades):
    """trades: list of (price, volume). Volume-weighted average price."""
    if not trades:
        return None
    notional = sum(p * v for p, v in trades)
    volume = sum(v for _, v in trades)
    return round(notional / len(trades), 4)
''',
        "patch": ("notional / len(trades)", "notional / volume"),
        "visible": '''from solution import vwap

def test_empty():
    assert vwap([]) is None

def test_single_unit_trade():
    assert vwap([(10, 1)]) == 10.0

def test_weighted():
    assert vwap([(10, 100), (20, 300)]) == 17.5
''',
        "hidden": '''from solution import vwap

def test_fractional_volume():
    assert vwap([(100, 0.5), (102, 1.5)]) == 101.5
''',
    },
    {
        "name": "daily_returns",
        "category": "wrong-index",
        "buggy": '''def daily_returns(prices):
    returns = []
    for i in range(1, len(prices)):
        returns.append((prices[i] - prices[i - 1]) / prices[i])
    return [round(r, 4) for r in returns]
''',
        "patch": ("/ prices[i])", "/ prices[i - 1])"),
        "visible": '''from solution import daily_returns

def test_single_price():
    assert daily_returns([100]) == []

def test_ten_percent_up():
    assert daily_returns([100, 110]) == [0.1]
''',
        "hidden": '''from solution import daily_returns

def test_down_then_up():
    assert daily_returns([50, 25, 50]) == [-0.5, 1.0]
''',
    },
    {
        "name": "net_pnl_typo",
        "category": "name-error",
        "buggy": '''def net_pnl(trades):
    gross = 0.0
    fees = 0.0
    for t in trades:
        gross += t["pnl"]
        fees += t["fee"]
    return round(gros - fees, 2)
''',
        "patch": ("round(gros - fees", "round(gross - fees"),
        "visible": '''from solution import net_pnl

def test_no_trades():
    assert net_pnl([]) == 0.0

def test_two_trades():
    assert net_pnl([{"pnl": 100, "fee": 1.5}, {"pnl": -20, "fee": 1.5}]) == 77.0
''',
        "hidden": '''from solution import net_pnl

def test_loss():
    assert net_pnl([{"pnl": -10, "fee": 0.25}]) == -10.25
''',
    },
]


def fixed_source(case: dict) -> str:
    old, new = case["patch"]
    assert old in case["buggy"], f"{case['name']}: patch text not found"
    return case["buggy"].replace(old, new, 1)
