# Trial analysis

- **Trial:** 5
- **Run:** C:\Users\Jack Attack\Repos\Linear-Regression-Database\runs\run_20261121_221956
- **Started:** 2026-11-22T00:44:15.447641+00:00
- **Symbol:** AAPL
- **Seed:** 4
- **Episodes:** 200
- **Test period:** 2025-07-03 to 2026-11-19
- **Net return:** -7.248%
- **Buy-and-hold:** -31.406%
- **Random baseline:** -99.138%
- **Sharpe:** -3.404
- **Trades:** 81

## Analysis

The learned policy beat the seeded random flat/long baseline. The policy completed 81 round-trip trades with 0.6% market exposure. Learned net return -7.248% versus random -99.138% and buy-and-hold -31.406%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Interpretation notes

- **Epsilon:** No universal optimum: epsilon is the training-time random-action chance, not decision quality. This run linearly decays the configured start to end; compare schedules across multiple seeds using validation data. Backtest prediction is greedy (epsilon=0).
- **Sharpe:** Annualized mean daily net return divided by daily return standard deviation (252 sessions/year, 0% risk-free rate); not prediction accuracy and not itself a comparison against random.
