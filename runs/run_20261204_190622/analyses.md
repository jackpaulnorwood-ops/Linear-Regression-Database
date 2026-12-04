# Training analyses

- **Symbol:** AAPL+ABBV+AMD+AMT+AMZN+BABA+BAC+BMY+C+CAT+CCL+CMCSA+CSCO+CSX+CVS+CVX+DIS+DUK+F+FCX+GM+GOOG+GOOGL+HD+INTC+JNJ+JPM+KO+MARA+MRK+MSFT+MU+NCLH+NEE+NKE+NVDA+PFE+PG+PLTR+SBUX+SCHW+SLB+TSLA+TSM+UBER+UPS+V+VZ+WFC+WMT+XOM
- **Trials:** 2
- **Episodes per trial:** 10
- **Seed:** 20

## Trial 1: AAPL+ABBV+AMD+AMT+AMZN+BABA+BAC+BMY+C+CAT+CCL+CMCSA+CSCO+CSX+CVS+CVX+DIS+DUK+F+FCX+GM+GOOG+GOOGL+HD+INTC+JNJ+JPM+KO+MARA+MRK+MSFT+MU+NCLH+NEE+NKE+NVDA+PFE+PG+PLTR+SBUX+SCHW+SLB+TSLA+TSM+UBER+UPS+V+VZ+WFC+WMT+XOM (seed 20)

- **Net return:** -12.748%
- **Sharpe:** -8.125
- **Trades:** 144
- **Details:** [`analysis.md`](trial_0001/analysis.md)

The learned policy beat the seeded random flat/long baseline. The policy completed 144 round-trip trades with 5.3% market exposure. Learned net return -12.748% versus random -92.062% and buy-and-hold -1.892%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Trial 2: AAPL+ABBV+AMD+AMT+AMZN+BABA+BAC+BMY+C+CAT+CCL+CMCSA+CSCO+CSX+CVS+CVX+DIS+DUK+F+FCX+GM+GOOG+GOOGL+HD+INTC+JNJ+JPM+KO+MARA+MRK+MSFT+MU+NCLH+NEE+NKE+NVDA+PFE+PG+PLTR+SBUX+SCHW+SLB+TSLA+TSM+UBER+UPS+V+VZ+WFC+WMT+XOM (seed 21)

- **Net return:** -0.031%
- **Sharpe:** -2.245
- **Trades:** 1
- **Details:** [`analysis.md`](trial_0002/analysis.md)

The learned policy beat the seeded random flat/long baseline. The policy completed 1 round-trip trades with 0.0% market exposure. Learned net return -0.031% versus random -91.387% and buy-and-hold -1.892%. This is one seed on one held-out period, not conclusive evidence of future performance.

## Run comparison

- [`trial_comparison.png`](./trial_comparison.png)
