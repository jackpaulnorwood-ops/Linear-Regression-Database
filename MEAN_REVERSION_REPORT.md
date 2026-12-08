# Causal mean-reversion study — 2026-12-08

## Result

The tested intraday reversal rules **did not produce repeatable profits after
costs**. Results do not establish that mean reversion is absent in all market
conditions; they show that these causal, long-only rules and execution
assumptions did not turn the previous retrospective association into a
reliable opportunity. No mean-reversion feature was added to the Q-learning
state, and no active model was modified.

All dates below have been researched before. This is exploratory walk-forward
validation, **not an untouched final test**. The earlier 2026-09-02 through
2026-09-30 reserve is excluded but was previously researched too. Do not use
this study to select a strategy and then describe any of these periods as
independent confirmation.

## Causal experiment

- AAPL, MSFT and SPY, with data loaded from 2024-01-01 up to but excluding
  2026-09-02. Expanding training precedes each validation fold:
  2025-01-01–2025-06-30, 2025-07-01–2025-12-31, and
  2026-01-01–2026-09-01.
- At each completed five-minute bar, features use only the current and
  previous bars. Signal thresholds are fitted per symbol on the preceding
  training window, never on the validation fold. No decision uses current-day
  closing statistics, future returns, future volatility or future bar
  availability. Calculating daily performance after the fact does not feed it
  back into decisions.
- Reversal entries are long-only when the latest 1-, 3- or 12-bar return or
  12-bar SMA distance is below both zero and its training 10th percentile.
  Another rule buys below the training 10th percentile of 12-bar range
  position. A sixth uses the 12-bar return rule only when current 12-bar
  volatility is no higher than its training 80th percentile. Thresholds are
  fixed during each validation fold. These rules do not buy every decline or
  short every rise.
- The momentum benchmark enters above both zero and the training 90th
  percentile of 12-bar return. A separate always-enter rule, cash and
  buy-and-hold are included. Each symbol has one independent capital sleeve,
  at most one position or pending order, no leverage and one third of initial
  capital. Sleeves compound separately, with no daily rebalancing.
- Decisions for fixed-horizon strategies are allowed from 10:35 New York time
  through enough clock time before the normal 16:00 close for the planned
  exit. This is a fixed clock rule, **not** a look-up of the day's eventual
  last bar. Early closes and missing bars can still delay exits overnight.
  Time-of-day group results below are descriptive, not an optimized filter.
- An entry order fills at the first *observed* bar close after submission.
  At 5, 15 or 60 minutes after entry, the fixed-horizon strategy submits an
  exit at the first observed close at or after the target, then fills at the
  next observed close. In complete five-minute data, actual holding times are
  therefore 10, 20 and 65 minutes, respectively. Orders are not silently
  dropped when the expected bar is missing; the simulator waits and reports
  delays. No order is initiated using knowledge of whether a future bar exists.
- The next-observed-close fill is a **model assumption**, not an observed
  broker fill. A real order may fill during a data gap at an unknown price,
  fail, or incur more slippage. Marks are stale while quotes are unavailable.
  Open positions at the fold boundary are marked at the last observed price
  without a hypothetical exit fee; pending orders are recorded. Daily-close
  drawdown may miss worse intraday drawdowns.
- Costs are 5 bps per side and a 15-bps stress case, each an assumed all-in
  allowance for spread, fees and adverse slippage, not a separately measured
  commission or calibrated execution model. Cost is applied on both entry
  and exit. The backtest does not model actual bid/ask, latency, market
  impact, partial fills, dividends or corporate actions.
- Buy-and-hold uses the same three sleeves and delayed-entry convention,
  pays entry cost, holds overnight and is marked to market at the end without
  an assumed exit cost. Cash returns zero. Three user-selected symbols are not
  a diversified or point-in-time universe.

## Net results by feature and horizon

Each cell is total portfolio return at 5 bps per side for fold 1 / 2 / 3.
The horizons name the **exit-submission target**; in complete data the actual
holding duration is one additional five-minute bar.

| Entry rule | 5-minute target | 15-minute target | 60-minute target |
|---|---|---|---|
| 1-bar decline | -52.40 / -35.19 / -50.14% | -44.48 / -29.16 / -43.26% | -27.61 / -19.16 / -25.88% |
| 3-bar decline | -45.10 / -26.47 / -37.07% | -37.60 / -24.03 / -33.79% | -26.49 / -16.42 / -21.74% |
| 12-bar decline | -38.63 / -21.67 / -35.97% | -31.46 / -15.72 / -27.57% | -18.71 / -8.13 / -16.56% |
| SMA distance | -40.57 / -24.60 / -37.31% | -32.10 / -17.91 / -26.21% | -19.81 / -10.28 / -16.20% |
| Range position | -38.82 / -38.29 / -39.83% | -31.71 / -31.30 / -32.91% | -21.10 / -19.95 / -21.20% |
| 12-bar decline, lower volatility | -15.50 / -15.24 / -20.15% | -10.77 / -11.27 / -14.87% | -9.06 / -6.57 / -8.69% |
| Momentum | -36.06 / -21.65 / -34.39% | -29.12 / -17.42 / -26.81% | -10.07 / -11.95 / -13.42% |

These are frequent-round-trip strategies, so accumulated transaction costs
are substantial; they are not returns from simply holding a stock. The
60-minute target generally loses less, partly because it trades less. It is
not demonstrated to be a profitable or generally optimal horizon. The
volatility condition lowers activity and losses, but does not show a positive
edge. Results include multiple explored variants and should not be treated as
independent trials.

For the 12-bar decline rule at the 60-minute target:

| Fold | Trades | Return | Annualized return | Sharpe | Daily max drawdown | Win rate | Profit factor | Approx. exposure |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 492 | -18.71% | -34.81% | -3.58 | 18.72% | 40.0% | .54 | 22.6% |
| 2 | 296 | -8.13% | -15.37% | -3.64 | 9.45% | 41.9% | .56 | 12.9% |
| 3 | 489 | -16.56% | -23.91% | -5.06 | 16.56% | 38.9% | .52 | 21.2% |

Sharpe uses daily returns with a zero risk-free rate and 252 sessions per
year. Exposure averages the per-symbol fractions at observed bars; it is not
a time-weighted account exposure measure. Profit factor uses unweighted
completed-trade percentage returns. Annualized numbers and Sharpe on these
short samples are descriptive, not forecasts.

At 15 bps per side, the 12-bar/60-minute rule returned -41.23%, -24.50%, and
-38.98%. Its average **gross** trade returns were -.025%, +.015%, and -.011%
across the three folds, against roughly 0.10% round-trip costs in the main
case. For comparison, the always-enter rule's gross trade averages at that
horizon were +.007%, -.012%, and approximately .000%; its selected trade
times differ because strategies have different open positions. The SMA
rule's corresponding gross averages were -.019%, +.001%, and +.004%. This
does not establish a stable, economically sufficient reversal signal.

## Q-learning and benchmarks

The existing scheduled Q trainer was run with the same expanding training
windows, 10 episodes, original state/features, 5-bps training cost and seeds
0, 1 and 2. A separate adaptive replay uses the existing flat/long Q-values,
including position-dependent exit decisions, at even UTC hours and minutes
00, 05 and 10; it fills on the next observed close. It uses independent
equal-capital sleeves rather than the paper trader's pooled ranking and
account sizing, and is therefore an **approximation**, not a reproduction of
actual Alpaca execution. It may hold overnight. The JSON also includes a
fixed-horizon Q-entry comparison on the same entry/exit schedule as the
reversal strategies.

| Validation fold | Q seed 0 | Q seed 1 | Q seed 2 | Buy-and-hold | Cash |
|---|---:|---:|---:|---:|---:|
| 1 | -15.77% | -19.34% | -15.41% | +2.23% | 0% |
| 2 | -4.86% | -4.11% | -10.88% | +12.70% | 0% |
| 3 | -2.34% | -6.02% | +2.09% | +11.98% | 0% |

Only one of nine Q results was positive, and none beat buy-and-hold. All nine
were negative at 15 bps per side; the fold-3 seed-2 result fell to -15.92%.
Some fold-1 and fold-2 Q positions remained open at the boundary, marked
without an assumed exit cost. This is not evidence that the paper trader
would obtain the same results.

## Symbols, trend and volatility

The following are **mean completed-trade net returns**, not portfolio returns,
for the 12-bar/60-minute rule, folds 1 / 2 / 3:

| Group | Fold 1 | Fold 2 | Fold 3 |
|---|---:|---:|---:|
| AAPL | -.125% | -.067% | -.152% |
| MSFT | -.128% | -.108% | -.083% |
| SPY | -.120% | -.079% | -.126% |
| Bearish symbol trend | -.138% | -.032% | -.118% |
| Bullish symbol trend | -.118% | -.104% | -.105% |
| Sideways symbol trend | -.102% | -.131% | -.102% |
| Lower intraday volatility | -.142% | -.067% | -.125% |
| Higher intraday volatility | -.115% | -.119% | -.100% |

Trend is the contemporaneously available return over the previous 390
observed regular-hours bars of the **same symbol**: bull above +1%, bear below
-1%, otherwise sideways. It is a rough trailing trend proxy, not a verified
market-wide regime; missing bars make its elapsed duration variable.
Volatility is the causal 12-bar standard deviation versus the symbol's
training 80th percentile. Grouping by regime is descriptive and sample sizes
vary. For example, fold 2's bear group has 111 trades, while its bull group
has 92. No subgroup above has a positive mean net trade in every fold.

For the same rule, afternoon mean net trade returns were -.090%, -.007% and
-.081%; morning returns were -.162%, -.142% and -.140%. This does not justify
selecting an afternoon filter from the same data and claiming validation.

## Missing bars and causality checks

For the 12-bar/60-minute rule, there were 492, 296 and 489 entry signals, and
all completed within their respective folds. Two fold-1 and two fold-2 exit
triggers were late because the target bar was missing. One fold-2 trigger was
2,600 minutes late. These trades were retained and valued at subsequent
observed closes rather than excluded based on future availability. The
adaptive Q baseline also encountered delayed exits, including one delay of
4,115 minutes in fold 2. Such data gaps and the assumed fills materially limit
confidence in execution results; they do not demonstrate that a live order
would have remained unfilled for that interval.

Regression tests verify that truncating future bars does not remove an
already-submitted entry, that missing entry and exit bars delay rather than
delete orders, that thresholds apply only to sufficiently extreme moves, and
that the adaptive Q exit uses the current position state. These tests are not
a complete proof against all sources of bias.

## Decision and reproduction

There is no demonstrated cost-surviving signal to justify integrating reversal
features into Q-learning. The previous within-session association used
retrospective ranks; this causal test did not reproduce a reliable tradeable
edge. Do not promote any candidate. Future research would need genuinely
prospective data, point-in-time universe membership, quote-level spread and
slippage, more realistic handling of missing observations and multiple-testing
controls before testing additional signal variants or Q-state changes.

```bash
PYTHONPATH=. python experiments/mean_reversion.py \
  --db /path/to/intraday_5m.sqlite --output /tmp/mean-reversion-results.json
```

The JSON retains every fold, strategy, cost level, horizon, seed, symbol and
regime breakdown. Database revisions may change results. The script only reads
the database and writes the requested research output; it does not connect to
Alpaca or write an active model.
