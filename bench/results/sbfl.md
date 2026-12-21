Fault localization on 21 bugs (no LLM). Lower EXAM = better.

| Formula | Top-1 | Top-3 | Top-5 | Not localized | Mean EXAM |
|---|---|---|---|---|---|
| ochiai | 5/21 | 12/21 | 15/21 | 2 | 0.728 |
| tarantula | 5/21 | 12/21 | 14/21 | 2 | 0.744 |
| dstar | 2/21 | 8/21 | 13/21 | 2 | 0.877 |

| Case | Bug line(s) | Ochiai rank | Tarantula | DStar |
|---|---|---|---|---|
| moving_average | [5] | 5 | 5 | 6 |
| compound_interest | [4] | 3 | 3 | 3 |
| max_drawdown | [10] | 9 | 9 | 9 |
| lots_mutable_default | [1] | - | - | - |
| business_day | [2] | 2 | 2 | 2 |
| trading_fee_tiers | [7] | 2 | 2 | 2 |
| binary_search_hang | [10] | - | - | - |
| top_words | [7] | 7 | 7 | 7 |
| flatten | [5] | 1 | 1 | 6 |
| parse_amount | [8] | 6 | 6 | 6 |
| late_binding_closure | [2] | 1 | 1 | 1 |
| dedupe_missing_add | [5] | 6 | 6 | 6 |
| portfolio_weights | [6] | 1 | 1 | 3 |
| loan_payment | [6] | 2 | 2 | 4 |
| fill_missing_falsy | [3] | 1 | 1 | 1 |
| shallow_copy | [3] | 4 | 4 | 4 |
| safe_ratio_swallow | [5, 6] | 2 | 2 | 4 |
| dict_mutation | [3] | 3 | 3 | 3 |
| vwap | [7] | 3 | 3 | 3 |
| daily_returns | [4] | 1 | 1 | 4 |
| net_pnl_typo | [7] | 4 | 6 | 4 |
