# Training analyses

- **Symbol:** AAPL
- **Trials:** 5
- **Episodes per trial:** 200
- **Seed:** 0

## Trial 1: AAPL (seed 0)

- **Net return:** -7.991%
- **Sharpe:** -3.710
- **Trades:** 87
- **Details:** [`analysis.md`](trial_0001/analysis.md)

The learned policy beat the seeded random flat/long baseline. The policy completed 87 round-trip trades with 0.7% market exposure. Learned net return -7.991% versus random -99.107% and buy-and-hold -31.406%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Trial 2: AAPL (seed 1)

- **Net return:** -8.801%
- **Sharpe:** -3.763
- **Trades:** 96
- **Details:** [`analysis.md`](trial_0002/analysis.md)

The learned policy beat the seeded random flat/long baseline. The policy completed 96 round-trip trades with 0.7% market exposure. Learned net return -8.801% versus random -99.144% and buy-and-hold -31.406%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Trial 3: AAPL (seed 2)

- **Net return:** -7.315%
- **Sharpe:** -3.601
- **Trades:** 82
- **Details:** [`analysis.md`](trial_0003/analysis.md)

The learned policy beat the seeded random flat/long baseline. The policy completed 82 round-trip trades with 0.6% market exposure. Learned net return -7.315% versus random -99.174% and buy-and-hold -31.406%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Trial 4: AAPL (seed 3)

- **Net return:** -6.576%
- **Sharpe:** -3.094
- **Trades:** 80
- **Details:** [`analysis.md`](trial_0004/analysis.md)

The learned policy beat the seeded random flat/long baseline. The policy completed 80 round-trip trades with 0.7% market exposure. Learned net return -6.576% versus random -99.307% and buy-and-hold -31.406%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Trial 5: AAPL (seed 4)

- **Net return:** -7.248%
- **Sharpe:** -3.404
- **Trades:** 81
- **Details:** [`analysis.md`](trial_0005/analysis.md)

The learned policy beat the seeded random flat/long baseline. The policy completed 81 round-trip trades with 0.6% market exposure. Learned net return -7.248% versus random -99.138% and buy-and-hold -31.406%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Run comparison

- [`trial_comparison.png`](./trial_comparison.png)
