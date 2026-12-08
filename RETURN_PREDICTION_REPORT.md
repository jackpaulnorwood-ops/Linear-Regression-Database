# Future-return prediction study — 2026-12-08

## Conclusion

**No tested model demonstrates consistent out-of-sample predictive ability.**
Linear and ridge regression were very close to a historical-mean forecast;
the random forest and gradient booster generally had higher mean squared
error. Directional logistic accuracy was near the historical direction
baseline. Differences varied across dates, symbols and horizons.

The expanded feature set did not reliably improve forecasts beyond the four
existing Q-learning features. One diagnostic suggests range position may
contribute conditional information to an expanded ridge model, but the
expanded model itself generally did not outperform the simpler feature set.
This is not evidence that the feature is independently useful.

The results do not prove stock returns are unpredictable. They do not measure
execution, costs, or a trading strategy, and cannot establish profitability.
Given the previous negative trading experiments and this weak forecast
evidence, further strategy or Q-learning complexity is **not justified by
these results alone**. The defensible next step is a pre-specified prediction
test on genuinely new, better-covered data before any trading optimization.

## Existing pipeline and experimental scope

- The original `train_model.py` predicts a three-bar return with a
  chronological session split, but filters observations by future consecutive
  bars. `prepare_bars` calculates 1-, 3- and 12-bar returns, 12-bar volatility,
  SMA distance, range position and relative volume from completed current and
  previous bars. Prior reports found no repeatable cost-surviving strategy and
  identified future-availability filtering as a source of bias.
- This research reads AAPL, MSFT and SPY regular-hours five-minute bars from
  2024-01-01 up to but excluding 2026-09-02. Expanding training windows end
  before three validation periods: Jan–Jun 2025, Jul–Dec 2025, and
  Jan–Aug 2026. **These periods were previously researched.** They are
  exploratory walk-forward evaluations, not a fresh final holdout. The
  previously examined September 2026 reserve is not read.
- Candidate predictions are made at the close of each feature-valid bar.
  Their 15-, 30-, 60- and 120-minute targets are close-to-close returns from
  that bar, not executable entry-to-exit returns. The normal 16:00 market
  clock is used to avoid initiating an intended target after the normal close;
  no observed end-of-day bar or future price is used to select a candidate.
  Early closes and gaps may still lead to delayed outcomes.
- Both feature sets use the **same candidates**, selected using only features
  available at the prediction time: (1) the four Q-state price/volatility
  features, and (2) those four plus existing relative volume, SMA distance,
  range position and decision time. Requiring these current features to be
  finite can exclude current observations; it is not based on future bars.
  No new technical indicator was added.
- Labels use the first observed close at or after the requested horizon.
  Predictions are generated for **all** selected candidates, regardless of
  outcome availability. If the exact target bar is missing, the later outcome
  is retained with its delay; if an outcome has not arrived before the fold
  ends, its prediction is counted as censored and cannot be scored. A missing
  exact-horizon price cannot be recovered from this dataset; delayed labels
  are not exactly 15-, 30-, 60- or 120-minute returns. Results can be biased
  by gaps, missing-label censoring and the different effective horizons.
- Training labels must have finished strictly before the validation boundary.
  Features, scalers, coefficients, tree fits and regime volatility cutoffs use
  only training data. Overlapping labels **within** a training or validation
  window remain; they are not independent observations. Previous validation
  periods enter later training windows, as in an expanding walk-forward
  evaluation. There is no random train/test split or validation threshold
  optimization.
- The database's revisions, adjustment policy, corporate actions and
  point-in-time universe membership are not independently verified. These
  three symbols are not a representative independent universe. Results have
  no measured broker execution costs, spread, slippage or capacity.

## Models and metrics

Fixed settings: ordinary least squares; ridge with alpha 100; logistic
regression with C 1 for the probability of a positive return; a random forest
with 30 trees, depth 5 and minimum leaf size 100; and histogram gradient
boosting with 60 iterations, seven leaf nodes, learning rate .05 and minimum
leaf size 100. Boosting early stopping is disabled to avoid an internal
random validation split. Linear, ridge and logistic models use scaling fitted
only on the training window. Forest and boosting were run with seeds 0, 1
and 2; deterministic models use seed 0.

Baselines predict zero return, the pooled historical training mean, the
per-symbol historical training mean, and the historical positive-return
frequency for direction. The positive class is return > 0; a zero outcome
is non-positive. Regression direction is the sign of its predicted return.
The zero-return predictor has no direction. Logistic probabilities are **not**
returns: its regression MSE and MAE are not reported; directional accuracy,
correlation with realized returns and Brier score are reported instead.

The JSON output includes MSE, MAE, directional accuracy, Pearson and Spearman
correlations, symbol/regime subgroups, delayed-label groups, all seeds, and
feature permutations. Return units are percentage points; MSE units are
percentage-points squared. Values are pooled over observations unless noted.

## Outcomes and missing bars

| Target | Fold 1: scored / delayed | Fold 2: scored / delayed | Fold 3: scored / delayed |
|---|---:|---:|---:|
| 15 min | 21,944 / 66 | 23,739 / 37 | 24,241 / 3 |
| 30 min | 20,870 / 69 | 22,620 / 57 | 23,086 / 3 |
| 60 min | 18,735 / 70 | 20,380 / 101 | 20,776 / 3 |
| 120 min | 14,610 / 65 | 15,926 / 195 | 16,156 / 3 |

No selected validation candidates in these folds were censored by the fold
end; this is a property of this sample, not a guarantee for future runs.
At 120 minutes in fold 2, 136 outcomes were more than an hour late and the
longest delay was 5,550 minutes. Fold-3 AAPL had three delayed outcomes up to
1,065 minutes at each horizon. Thus overall metrics include some overnight or
multi-day outcomes. The JSON separately reports on-time and delayed scores;
on-time-only results are a **future-availability-conditioned diagnostic**,
not the primary unbiased result.

## Forecast results

Historical-mean baseline values, shown as MSE / MAE:

| Horizon | Fold 1 | Fold 2 | Fold 3 |
|---|---:|---:|---:|
| 15 min | .06714 / .1590 | .02118 / .1013 | .03869 / .1373 |
| 30 min | .13155 / .2233 | .04141 / .1419 | .07485 / .1930 |
| 60 min | .26333 / .3191 | .07730 / .1937 | .14092 / .2675 |
| 120 min | .54548 / .4656 | .14311 / .2672 | .27130 / .3720 |

Zero and per-symbol-mean forecasts were also tested. At 60 minutes, zero
forecast MSE was .263325, .077293 and .140914; per-symbol historical-mean
MSE was .263348, .077340 and .140921. Neither creates a materially different
conclusion.

The next table shows the percentage reduction in MSE versus the pooled
historical mean: `100 × (1 − model MSE / baseline MSE)`. Positive is better.
Each cell is fold 1 / 2 / 3 using **only the original Q features**, seed 0.
These are relative error differences, not portfolio returns.

| Horizon | Linear | Ridge | Random forest | Gradient boosting |
|---|---|---|---|---|
| 15 min | +.04 / -.13 / -.06 | +.04 / -.13 / -.06 | -.35 / -.14 / -.41 | -.29 / -.06 / -.43 |
| 30 min | -.04 / -.07 / -.01 | -.04 / -.07 / -.01 | -1.15 / -.34 / -.77 | -.66 / -.36 / -1.02 |
| 60 min | +.02 / -.05 / -.07 | +.02 / -.05 / -.07 | -.42 / -.34 / -1.48 | -.19 / -.28 / -1.51 |
| 120 min | -.11 / +.20 / -.50 | -.11 / +.20 / -.49 | +.03 / +.25 / -1.30 | +.20 / +.32 / -1.41 |

For example, at 60 minutes, original-feature ridge MAE was .31905, .19379 and
.26754, compared with baseline .31911, .19371 and .26748. Its Pearson
correlations were +.018, +.009 and -.001. The 60-minute random forest's MAE
was .32100, .19411 and .26895; boosting's was .32073, .19406 and .26905.
No forecast consistently improved across the three periods.

Original-feature logistic directional accuracy, fold 1 / 2 / 3, was 50.46 /
50.41 / 49.89% at 15 minutes; 50.75 / 50.24 / 50.04% at 30; 50.62 / 51.40 /
49.24% at 60; and 50.90 / 51.26 / 49.52% at 120. At 60 minutes the
historical-direction baseline was 50.79 / 51.27 / 49.68%. Logistic Brier
scores were .25105 / .24974 / .25030, versus baseline .25003 / .24984 /
.25028. These small differences are not evidence of stable skill.

Original-feature ridge beat the pooled-mean MSE in 3 of 12 fold/horizon
comparisons. Forest seeds 0 / 1 / 2 beat it in 2 / 1 / 2 of 12; their mean
relative MSE changes were approximately -.535 / -.535 / -.537%. Boosting
seeds each beat it in 2 of 12 and averaged about -.474%. These overlapping
comparisons are not independent.

As an uncertainty diagnostic, whole sessions were bootstrapped 1,000 times for
the **equal-day mean** squared-error improvement over the historical mean.
None of the 12 original-feature linear or ridge intervals had a lower 95%
bound above zero. These intervals are descriptive: they do not adjust for
multiple models/horizons, previous experimentation or dependence between
days, and equal-day weighting differs from the pooled MSE above.

## Symbols, regimes and features

At 60 minutes, original-feature ridge's MSE improvement over the historical
mean was +.06 / -.03 / +.14% for AAPL, approximately .00 / -.09 / -.23%
for MSFT, and -.06 / -.01 / -.05% for SPY. Across all 12 fold/horizon
combinations it beat the baseline in 5 for AAPL, 2 for MSFT and 5 for SPY.
For the same 60-minute model, Pearson correlation by symbol was
.018 / .010 / .041 for AAPL, .020 / .002 / -.032 for MSFT, and
.005 / .014 / .006 for SPY.

Regimes are computed using only contemporaneously available history: a
symbol's return over 390 previously observed regular-hours bars is bullish
above +1%, bearish below -1%, and otherwise sideways. Missing bars make the
elapsed time variable; this is not a market-wide regime classifier. High
intraday volatility means current 12-bar volatility exceeds that symbol's
training 80th percentile.

For 60-minute original-feature ridge, bullish MSE improvements were +.01 /
.05 / -.19%; bearish improvements were +.08 / +.14 / -.03%; and sideways
improvements were -.34 / -.36 / +.16%. High-volatility improvements were
.06 / .10 / -.20%. The direction changes across folds and no robust
regime-specific result is established.

The extended ridge model beat original-feature ridge in only 3 of 12 paired
MSE comparisons and was worse by an average .161% relative MSE. The extended
forest beat its original-feature counterpart in 6 of 12 but was worse on
average; extended boosting won 3 of 12. Neither demonstrates a consistent
gain beyond the Q-state features.

Within-symbol/session permutation of range position increased the expanded
ridge model's 60-minute MSE by .001292, .000805 and .001100 in the three
folds; permuting SMA distance instead *decreased* MSE in all three. This is
an offline diagnostic, not a causal intervention or trading signal. Strong
correlations among features mean independent permutation can create
unrealistic feature combinations, and the expanded ridge model nevertheless
had worse overall MSE than its original-feature counterpart in all three
60-minute folds. Other feature effects changed sign across horizons or
periods; no individual feature is established as independently predictive.

## Reproduction and safeguards

```bash
PYTHONPATH=. python experiments/return_prediction.py \
  --db /path/to/intraday_5m.sqlite --output /tmp/return-prediction-results.json \
  --dataset-dir /tmp/return-prediction-data
```

The optional dataset directory receives one CSV per horizon, including every
candidate and any unavailable outcome. These files contain **future labels**
for research, not decision-time features; `timestamp` and `label_time` are
bar-start times, and bar closes occur five minutes later. A consumer must
apply the fold boundary and label-maturity purge before training or scoring.
The script persists aggregated results separately. It does not write or load
an active Q model, choose trading thresholds, connect to Alpaca or place
orders. Database updates may change results. Tests cover causal candidate
selection, delayed and censored labels, chronological boundary purging and
classification metric semantics.
