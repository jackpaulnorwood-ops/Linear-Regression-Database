# Trial analysis

- **Trial:** 2
- **Run:** /home/compsci/Desktop/jacknorwood_machinelearning/Github Repos/Linear-Regression-Database/runs/run_20261204_185917
- **Started:** 2026-12-04T19:03:36.159781+00:00
- **Symbol:** AAPL+ABBV+AMD+AMT+AMZN+BABA+BAC+BMY+C+CAT+CCL+CMCSA+CSCO+CSX+CVS+CVX+DIS+DUK+F+FCX+GM+GOOG+GOOGL+HD+INTC+JNJ+JPM+KO+MARA+MRK+MSFT+MU+NCLH+NEE+NKE+NVDA+PFE+PG+PLTR+SBUX+SCHW+SLB+TSLA+TSM+UBER+UPS+V+VZ+WFC+WMT+XOM
- **Seed:** 21
- **Episodes:** 10
- **Test period:** 2026-09-24 to 2026-12-03
- **Net return:** -0.031%
- **Buy-and-hold:** -1.892%
- **Random baseline:** -91.387%
- **Sharpe:** -2.245
- **Trades:** 1

## Analysis

The learned policy beat the seeded random flat/long baseline. The policy completed 1 round-trip trades with 0.0% market exposure. Learned net return -0.031% versus random -91.387% and buy-and-hold -1.892%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Interpretation notes

- **Epsilon:** No universal optimum: epsilon is the training-time random-action chance, not decision quality. This run linearly decays the configured start to end; compare schedules across multiple seeds using validation data. Backtest prediction is greedy (epsilon=0).
- **Sharpe:** Annualized mean daily net return divided by daily return standard deviation (252 sessions/year, 0% risk-free rate); not prediction accuracy and not itself a comparison against random.
