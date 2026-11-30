# Trial analysis

- **Trial:** 4
- **Run:** C:\Users\Jack Attack\Repos\Linear-Regression-Database\runs\run_20261122_034626
- **Started:** 2026-11-22T03:54:59.673478+00:00
- **Symbol:** AAPL
- **Seed:** 3
- **Episodes:** 20
- **Test period:** 2025-07-03 to 2026-11-19
- **Net return:** -0.036%
- **Buy-and-hold:** -31.406%
- **Random baseline:** -99.307%
- **Sharpe:** -1.255
- **Trades:** 2

## Analysis

The learned policy beat the seeded random flat/long baseline. The policy completed 2 round-trip trades with 0.0% market exposure. Learned net return -0.036% versus random -99.307% and buy-and-hold -31.406%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Interpretation notes

- **Epsilon:** No universal optimum: epsilon is the training-time random-action chance, not decision quality. This run linearly decays the configured start to end; compare schedules across multiple seeds using validation data. Backtest prediction is greedy (epsilon=0).
- **Sharpe:** Annualized mean daily net return divided by daily return standard deviation (252 sessions/year, 0% risk-free rate); not prediction accuracy and not itself a comparison against random.
