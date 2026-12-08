# Exploratory feature-signal study — 2026-12-08

## Conclusion

The existing features show **small, changing associations**, but this study
does not establish an exploitable, repeatable net-of-cost signal. There is a
notable, repeatable *within-session diagnostic* association between the
12-bar return or SMA distance and the following five-minute return. However,
its within-session ranking uses the entire session retrospectively; it is not
an implementable signal. It requires a separate causal, pre-registered test.
The multivariate models generally fail to improve on a training-mean forecast
and almost never predict enough gross return to cover costs.

Continue Q-learning only as a **research baseline**, not as a deployment
candidate. This experiment does not justify adding an RL architecture or
modifying its reward. In particular, it does not prove that the features
contain no nonlinear, longer-horizon or other conditional signal.

## Protocol and limitations

- Read-only local five-minute bars for AAPL, MSFT and SPY, loaded from
  2024-01-01 up to but excluding 2026-09-02. Training expands from 2024-01-01;
  validation folds are 2025-01-01–2025-06-30, 2025-07-01–2025-12-31,
  and 2026-01-01–2026-09-01. Sessions, not random rows, are split.
  The earlier comparison's 2026-09-02–2026-09-30 reserve is not read. It was
  previously researched and is not a clean final holdout. These validation
  dates have also been researched before, so this is exploratory, not a
  genuinely unseen final test.
- Feature calculations reuse `prepare_bars`: 1-, 3-, and 12-bar returns,
  12-bar return standard deviation, 12-bar volume/mean volume, close/SMA
  distance and close's 12-bar high–low range position. Every indicator uses
  completed current and prior bars within the same session. Scalers, Q bins,
  regression coefficients and the high-volatility cutoff use training data.
- For a decision at bar close *t*, entry is the **next bar's close** and exit
  is that entry close plus 1, 3 or 12 bars: 5, 15 or 60 minutes of market
  exposure. Signals are only examined in non-overlapping slots, independently
  per symbol; the position is forcibly closed at the end of each slot.
  A new decision may be made at the prior exit close, with entry one bar later.
  This explicitly differs from the original adaptive Q policy.
- Samples are included only when the future entry, exit and all intervening
  bars are present and consecutive in the same session. This **complete-case
  filter uses future data availability** and cannot be executed as a live
  entry filter. It can bias results by excluding difficult periods; it is a
  descriptive research constraint, not a realistic missing-fill policy.
  Coverage is incomplete, especially AAPL and SPY. No results based on this
  filter constitute a clean tradable backtest.
- Costs are fixed 5 bps per side, with 15 bps per side as a stress case,
  applied multiplicatively to entry and exit. They are assumed all-in costs,
  not calibrated slippage or broker fills. No order latency, market impact,
  partial fills, dividends, split adjustments, shorting or borrowing costs are
  modelled. The current three-symbol universe is not point-in-time selected.
- Strategies have three equal capital sleeves, rebalanced daily; missing symbol
  sessions remain in cash. Repeated trades compound inside each sleeve during
  the day. Exposure is an approximation: holding bars divided by available
  **feature-valid** bars across symbols, not all market bars.
  True buy-and-hold buys each sleeve at the second feature-valid bar and holds
  to the end of the fold, including overnight, paying entry cost and being
  marked to market without an assumed exit. It is not the fixed-horizon
  always-long strategy.
- Rank correlations are descriptive. The daily-IC bootstrap resamples whole
  dates 1,000 times and averages per-symbol, per-session Spearman correlations
  when at least five non-overlapping slots are present. Its 95% intervals do
  not correct for multiple comparisons, serial dependence between days,
  prior experimentation or universe selection. Within-day diagnostics rank
  and center using observations from the **entire** day, including later
  observations; never use them directly as features.

## Predictive information and redundancy

The table gives pooled out-of-sample Spearman correlation with the subsequent
return. Rows show folds 1 / 2 / 3. Values near zero are small effects and do
not establish statistical or economic significance.

| Feature | 5 min | 15 min | 60 min |
|---|---|---|---|
| 1-bar return | .027 / .015 / .017 | .036 / .020 / -.005 | -.017 / -.013 / -.003 |
| 3-bar return | .034 / .009 / .016 | .032 / -.001 / -.021 | -.004 / .027 / .009 |
| 12-bar return | .023 / .006 / .020 | .022 / -.018 / -.008 | .032 / -.032 / .006 |
| 12-bar volatility | .005 / -.014 / .000 | -.005 / -.005 / -.002 | -.017 / .028 / .032 |
| Relative volume | .000 / .004 / -.003 | .001 / .022 / -.020 | .011 / -.014 / -.028 |
| SMA distance | .029 / .002 / .015 | .034 / -.013 / -.024 | .024 / -.013 / .020 |
| Range position | .026 / .008 / .024 | .030 / -.006 / -.008 | .021 / -.016 / .023 |

For five-minute targets, the average **within-session** daily IC for 12-bar
return was -.050, -.049, and -.037 in the three folds; bootstrap intervals
were [-.073, -.027], [-.068, -.028], and [-.060, -.017]. SMA distance
showed -.052, -.062, and -.041, with intervals [-.078, -.027], [-.083, -.040],
and [-.062, -.021]. These are retrospective within-session diagnostics, not
causal predictions. Their sign differs from the positive pooled correlations,
which warns that aggregation, time-of-day, day-level market moves or other
confounding can reverse the apparent relationship. These hypotheses have not
been separated here.

Relative volume has near-zero pooled correlations at five minutes and changes
sign at longer horizons; volatility also has no stable direction. Neither is
shown to be useful by itself. The SMA-distance and range-position features are
highly redundant: their validation Spearman correlation is approximately .92
in each fold at the 15-minute horizon; 12-bar return versus SMA distance is
.78–.80. Redundancy does not prove either is universally harmful.

Single-feature regressions and leave-one-feature-out ablations are recorded in
the machine-readable results. For 15-minute targets, removing 3-bar return
from the expanded model worsened validation MSE by 1.05% in fold 1 but
improved it by 0.99% and 0.64% in folds 2 and 3. This is unstable conditional
importance, not proof the feature is inherently harmful. Adding all three
extra features improved forecast R² in fold 1, but worsened it in folds 2
and 3. Individual symbol correlations vary, especially in the final fold;
pooled results should not be assumed to generalize to every stock.

## Forecasts and costed strategies

Ridge regression uses standardized training features and fixed alpha 100.
The original feature set is compared with the expanded seven-feature set and
the training-mean forecast. Out-of-sample R² below zero means worse MSE than
the training-mean prediction. The strategy enters only if predicted gross
return exceeds 0.10%, the approximate two-sided 5-bps cost; the same fixed
threshold is retained in the 15-bps stress test. Ridge is deterministic, so
seeds do not change it.

| Horizon | Validation fold | Original R² | Expanded R² | Original net return | Expanded net return | Buy-and-hold |
|---|---:|---:|---:|---:|---:|---:|
| 5 min | 1 | -.0069 | -.0070 | 0.00% | -0.31% | +2.23% |
| 5 min | 2 | -.0045 | -.0049 | 0.00% | 0.00% | +12.70% |
| 5 min | 3 | -.0016 | -.0017 | 0.00% | 0.00% | +11.98% |
| 15 min | 1 | +.0079 | +.0109 | +2.69% | +2.72% | +2.23% |
| 15 min | 2 | -.0087 | -.0117 | -0.23% | 0.00% | +12.70% |
| 15 min | 3 | -.0044 | -.0090 | -0.07% | -0.54% | +11.98% |
| 60 min | 1 | -.0045 | -.0052 | -0.61% | -1.64% | +2.23% |
| 60 min | 2 | -.0011 | -.0058 | 0.00% | 0.00% | +12.70% |
| 60 min | 3 | -.0006 | -.0015 | 0.00% | 0.00% | +11.98% |

At 15 minutes, fold 1's original regression made only four trades, with
0.1% approximate exposure, annualized return +5.63%, Sharpe 1.56, zero measured
drawdown, and 100% wins. These very sparse short-sample metrics are unstable;
the expanded model made nine trades. At 15 bps per side their fold-1 returns
were +2.41% and +2.11%; neither produced a repeatable result across folds.
Large market moves occurred on 2025-04-09; this study did not establish that
the few profitable trades generalize beyond exceptional sessions.

The 60-minute horizon reduces forced turnover but remains negative or flat
for ridge; 15 minutes has the only positive regression fold but not a
repeatable advantage. Five minutes is too costly under this particular
round-trip design. No horizon is established as best.

### Q-learning and simple baselines

For a controlled signal comparison, the **existing scheduled Q trainer** was
fit on each expanding window with 10 episodes, epsilon 1.0→0.05, 5-bps training
cost, and seeds 0–2. At every slot its greedy *flat-state* Q signal chooses
whether to enter; exits are forcibly determined by the common horizon. Thus
this is **not** the original scheduled policy's adaptive holding/exit
backtest, and does not prove that the original policy would suffer these
exact losses. It tests whether its entry signal adds value in this common
fixed-horizon protocol. Q training includes overnight scheduled returns,
unlike these intraday fixed-horizon targets; this mismatch limits the
comparison.

| Horizon | Fold | Q seed 0 | Q seed 1 | Q seed 2 | Momentum rule | Cash |
|---|---:|---:|---:|---:|---:|---:|
| 5 min | 1 | -50.03% | -53.21% | -50.42% | -82.38% | 0% |
| 5 min | 2 | -50.54% | -51.63% | -57.06% | -87.19% | 0% |
| 5 min | 3 | -42.48% | -38.99% | -43.30% | -86.26% | 0% |
| 15 min | 1 | -24.31% | -27.54% | -24.39% | -57.40% | 0% |
| 15 min | 2 | -30.27% | -31.36% | -33.83% | -64.87% | 0% |
| 15 min | 3 | -24.61% | -21.11% | -26.88% | -64.70% | 0% |
| 60 min | 1 | -3.32% | -6.21% | -7.80% | -22.20% | 0% |
| 60 min | 2 | -15.74% | -12.45% | -14.64% | -31.36% | 0% |
| 60 min | 3 | -9.87% | -8.64% | -12.50% | -28.17% | 0% |

Momentum enters when the 12-bar return is positive. The large losses arise
from frequent forced round trips; they do not represent losses from holding an
unchanged position. At 15 minutes, Q seed 0 made 1,065 / 1,035 / 818 trades,
with win rates 25.8% / 19.5% / 26.5%, profit factors .36 / .14 / .24,
approximate exposures 13.9% / 12.5% / 9.7%, and maximum drawdowns
24.31% / 30.27% / 24.61%. At 15 bps per side its returns were
-62.75% / -64.99% / -56.26%. In this test, Q entry signals beat the
high-turnover momentum rule but not cash or the sparse regression rule.

## Regimes

Bull, bear and sideways use **prior completed session** 20-session return:
above +2%, below -2%, or otherwise. High volatility means the prior 20-session
close-to-close standard deviation exceeds the median from training sessions;
other observations are low volatility. These are descriptive per-symbol
regimes, not forecasts of future regimes. Regime categories can overlap across
symbols on a date.

For 15-minute targets, 1-bar return IC in fold 1 was -.016 bull, +.073 bear,
and -.007 sideways; high- versus low-volatility IC was +.051 versus -.028.
In fold 2 those were +.021 / +.024 / +.015 and +.016 / +.021. In fold 3
they were approximately .000 / .000 / -.012 and -.020 / +.045. Direction
and magnitude are not stable enough to identify a reliable regime rule.

Q seed 0's mean completed 15-minute trade return after 5-bps-per-side costs
was negative in every trend and volatility regime in every fold. For example,
bear-market means were -.061%, -.110%, and -.096%; high-volatility means were
-.076%, -.103%, and -.109%. These are unweighted trade averages, not
portfolio returns. Other seeds and regime sample counts are in the results.

## Next experiment

Pre-register a small, causal test of the observed within-session reversal:
use only training-fitted or trailing, decision-time-available normalization
of 12-bar return/SMA distance, compare against cash and a simple time-of-day
baseline, and use an execution simulator that resolves missing next bars
without filtering entries based on future availability. Measure net results
with non-overlapping trades, confidence intervals clustered by session, cost
stress, other independently selected symbols, and a genuinely prospective
locked test. Do not select thresholds on that final test. Only pursue Q-learning
changes if such a signal remains robust and an adaptive Q policy adds value
over the simple baseline under the same execution assumptions.

## Reproduction

```bash
PYTHONPATH=. python experiments/feature_signal.py \
  --db /path/to/intraday_5m.sqlite --output /tmp/feature-signal-results.json
```

The JSON contains all folds, horizons, model ablations, symbol/regime
correlations, bootstrap intervals and trading metrics. Database revisions may
change results. No active model is written and no trading service is contacted.
