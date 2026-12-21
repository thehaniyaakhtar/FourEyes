"""Record real model replies for every demo, so each one can be replayed in the app.

    export GROQ_API_KEY=gsk_...
    python -m bench.record_demos            # ledgerkit branches + a few benchmark snippets
    git add recordings && git commit -m "Record demo runs" && git push

Paced to respect free-tier rate limits. Re-run any time; existing recordings are overwritten.
"""

import time

from foureyes.__main__ import main

REPOS = [
    "https://github.com/thehaniyaakhtar/ledgerkit",
    "https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/fx-cross-rate",
    "https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/var-off-by-one",
]
CASES = ["vwap", "max_drawdown", "lots_mutable_default", "trading_fee_tiers"]

if __name__ == "__main__":
    for url in REPOS:
        print(f"\n=== {url}")
        main(["--repo", url, "--record"])
        time.sleep(20)
    for case in CASES:
        print(f"\n=== {case}")
        main(["--case", case, "--record"])
        time.sleep(10)
