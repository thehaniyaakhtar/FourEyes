Repo-level fault localization on ledgerkit (no LLM). Rank of the real bug line among every executed line in the repo.

| Case | Bug | Rank | Executed lines | Bug file sent to model |
|---|---|---|---|---|
| daycount-act365f (cross-file) | ledgerkit/daycount.py:21 | 1 | 41 | yes |
| fx-cross-rate | ledgerkit/fx.py:10 | 2 | 41 | yes |
| var-off-by-one | ledgerkit/risk.py:16 | 3 | 41 | yes |
