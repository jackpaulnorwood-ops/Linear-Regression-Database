# Trial analysis

- **Trial:** 5
- **Run:** C:\Users\Jack Attack\Repos\Linear-Regression-Database\runs\run_20261122_032438
- **Started:** 2026-11-22T03:40:17.908080+00:00
- **Symbol:** AAPL
- **Seed:** 4
- **Episodes:** 20
- **Test period:** 2025-07-03 to 2026-11-19
- **Net return:** -26.979%
- **Buy-and-hold:** -31.406%
- **Random baseline:** -99.138%
- **Sharpe:** -8.358
- **Trades:** 316

## Analysis

The learned policy beat the seeded random flat/long baseline. The policy completed 316 round-trip trades with 3.8% market exposure. Learned net return -26.979% versus random -99.138% and buy-and-hold -31.406%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Interpretation notes

- **Epsilon:** No universal optimum: epsilon is the training-time random-action chance, not decision quality. This run linearly decays the configured start to end; compare schedules across multiple seeds using validation data. Backtest prediction is greedy (epsilon=0).
- **Sharpe:** Annualized mean daily net return divided by daily return standard deviation (252 sessions/year, 0% risk-free rate); not prediction accuracy and not itself a comparison against random.
