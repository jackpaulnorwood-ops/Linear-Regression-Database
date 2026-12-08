# Q-learning improvement log

## Scope and safety

- Goal: improve historical held-out performance while maintaining repeatable, chronological validation.
- The baseline currently produces no trades across five AAPL trials, so deployment is not supported yet.
- This log records code changes, experiments, outcomes, and deployment recommendations.
- Historical results do not establish future profitability.

## Experiment 1 — entry reward

- Status: Complete
- Hypothesis: a training-only entry bonus may overcome conservative Q-values and create exploratory long positions.
- Configuration: AAPL, 5 trials, 200 episodes, seeds 0–4, epsilon 1.0 to 0.05, transaction cost 5 bps.
- Change: `--entry-bonus-bps 5` versus the baseline `0` bps.
- Backtest: held-out period 2025-07-03 to 2026-11-19.
- Expected outcome: additional entries or an increase in net return. A small trade increase with lower risk-adjusted performance will not count as improvement.
- Outcome: The entry bonus successfully stopped four of five? Actually the models traded, but every trial had a negative held-out net return. Trial net returns were -4.776%, -0.372%, -7.133%, -1.523%, and -2.240%: mean -3.209%, median -2.240%. Sharpe values were -5.242, -1.608, -5.372, -2.296, and -2.950: mean -3.494, median -2.950. Maximum drawdowns were 4.776%, 0.372%, 7.136%, 1.523%, and 2.247%: mean 3.211%, median 2.247%. Completed trades were 56, 3, 58, 16, and 19: mean 30.4, median 19.
- Decision: Not an improvement. The entry bonus increased activity but degraded net return and Sharpe consistently enough to reject 5-bps entry reward as a standalone improvement.
- Next experiment: retain the 5-bps entry bonus, but increase transaction cost from 5 to 10 bps. This is intended to reduce excessive entry/exit activity while testing whether fewer trades improve return and drawdown.

## Experiment 2 — entry reward plus higher transaction cost

- Status: Complete
- Hypothesis: retaining the 5-bps entry bonus may still generate tradable states, while a 10-bps position-change cost will penalize churn and potentially improve net return and drawdown.
- Configuration: AAPL, 5 trials, 200 episodes, seeds 0–4, epsilon 1.0 to 0.05, transaction cost 10 bps, entry bonus 5 bps.
- Change: `--cost-bps 10` versus Experiment 1's 5-bps cost, while holding the entry bonus and all other baseline settings constant.
- Backtest: held-out period 2025-07-03 to 2026-11-19.
- Expected outcome: fewer completed trades and lower turnover. Improvement requires positive relative net return, higher or less-negative Sharpe, lower drawdown, and repeatability across seeds.
- Outcome: All five trials remained flat. Completed trades were 0, 0, 0, 0, and 0. Net returns were 0.00%, 0.00%, 0.00%, 0.00%, and 0.00%; mean and median were 0.00%. Sharpe values were 0.000 across all five trials. Maximum drawdowns were 0.00% across all five trials.
- Decision: Not an improvement. The 10-bps transaction cost suppressed every entry, yielding the same no-trade baseline without evidence of better feature-policy learning. The combination of 5-bps entry reward and 10-bps transaction cost is rejected.

## Experiment 3 — lower entry reward

- Status: Complete
- Hypothesis: a 1-bps training-only entry bonus may create enough exploration to find opportunities without generating the heavy negative-mean activity seen at 5 bps.
- Configuration: AAPL, 5 trials, 200 episodes, seeds 0–4, epsilon 1.0 to 0.05, transaction cost 5 bps, entry bonus 1 bps.
- Change: `--entry-bonus-bps 1` versus both baseline 0 bps and Experiment 1 5 bps.
- Backtest: held-out period 2025-07-03 to 2026-11-19.
- Expected outcome: selective entries with lower turnover than 5 bps and a less-negative or positive net result.
- Outcome: All five trials remained flat. Completed trades were 0, 0, 0, 0, and 0. Net returns were 0.00%, 0.00%, 0.00%, 0.00%, and 0.00%; mean and median were 0.00%. Sharpe values were 0.000 across all five trials. Maximum drawdowns were 0.00% across all five trials.
- Decision: Not an improvement. The 1-bps entry bonus did not stimulate tradable activity. Entry-bonus tuning is rejected as a productive next direction.

## Experiment 4 — enriched 12-bar volume feature

- Status: Complete
- Hypothesis: the original 4-feature state omits volume participation; adding a 12-bar volume ratio may improve state discrimination and policy behavior.
- Configuration: AAPL, 5 trials, 200 episodes, seeds 0–4, epsilon 1.0 to 0.05, transaction cost 5 bps, entry bonus 0 bps.
- Change: model feature list expanded from 4 to 5 features, adding `volume_ratio_12`; model version advanced to 2.
- Outcome: Trial net returns were -7.991%, -8.801%, -7.315%, -6.576%, and -7.248%. Mean -7.586%, median -7.315%. Sharpe values were -3.710, -3.763, -3.601, -3.094, and -3.404%; mean -3.514, median -3.601. Drawdowns were 7.99%, 8.83%, 7.31%, 6.58%, and 7.43%; mean 7.628%, median 7.43%. Completed trades were 87, 96, 82, 80, and 81.
- Decision: Rejected. The enriched feature increased trading activity but worsened every seed's net return and risk-adjusted result compared with the no-trade baseline. Return to the stable 4-feature implementation until a separate validation period and state-coverage test are available.

## Baseline reference

Source: `runs/run_20261121_062003/`

- Five trials.
- Mean net return: 0.00%
- Mean Sharpe: 0.000
- Mean completed trades: 0
- Mean maximum drawdown: 0.00%
- Entry bonus: 0 bps

## Decision rules

- A run is improved only if it exceeds baseline median net return and does not materially worsen Sharpe, maximum drawdown, or repeatability.
- One profitable seed will not count as evidence.
- No active model or live/paper-deployment change will be made without repeated positive validation.

## Code-change 1 — default paper-readiness guard

- Added `paper_ready: false` and a review reason to every newly saved model.
- Paper submissions now require `PAPER_TRADING_ENABLED=true`.
- Pooled multi-symbol models are rejected for paper submission because they cannot be mapped safely to one Alpaca symbol.
- Added a GitHub Actions workflow that defaults to dry-run decisions and requires manual dispatch plus repository configuration for submissions.
- No model is currently paper-ready.

## Code-change 2 — validation framework

- Added optional `--validation-fraction` and `--test-fraction` chronological split controls.
- When validation is enabled, each trial backtests separately on validation and final held-out data.
- Promotion decisions must compare both periods and repeated seeds rather than selecting on test performance alone.

## Validation 1 — unit tests

- Ran `python -m unittest tests.test_q_learning`.
- Result: 15 tests passed.
- Covered: data windows, training, backtests, logs, model round-trip, archiving, and visualizations.
- Added: newly saved models default to `paper_ready: false`.

## Validation 2 — stable four-feature restoration

- Restored model version 1 with the original 1-, 3-, 12-bar returns, 12-bar volatility, and no volume-ratio state feature.
- The volume-ratio field remains available as a diagnostic data field but is not used in model states.
- Ran `python -m unittest tests.test_q_learning`.
- Result: 16 tests passed.
- State coverage diagnostics: `state_count` and `long_preferred_state_count` are stored in saved model metadata.

## Next phase — code-level state and reward diagnosis

- Identify why greedy policies consistently select flat.
- Audit feature coverage, state visitation, terminal updates, and reward magnitudes.
- Add a held-out validation period separate from the current test period.
- Reconsider richer features or a market-neutral benchmark before selecting a deployment model.

## Experiment 5 — richer trend and range-position features

- Status: Complete
- Hypothesis: 1-, 3-, and 12-bar returns plus volatility alone may not encode trend position sufficiently. SMA-distance and range-position features should improve state discrimination without repeating the rejected volume feature.
- Configuration: AAPL, 5 trials, 20 episodes, seeds 0–4, epsilon 1.0 to 0.05, transaction cost 5 bps, entry bonus 0 bps.
- Change: model version advanced to 2 and state features expanded to 6 fields.
- Backtest: held-out period 2025-07-03 to 2026-11-19.
- Success criteria: at least several trades across trials, median net return not worse than the baseline 0.00%, positive median Sharpe or risk improvement, and repeatability across seeds.
- Outcome: Trial net returns were -26.162%, -27.195%, -27.479%, -26.709%, and -26.979%; mean -26.905%, median -26.979%. Sharpe values were -7.779, -7.320, -8.347, -7.224, and -8.358; mean -7.806%, median -7.779. Maximum drawdowns were 26.16%, 27.39%, 27.68%, 26.91%, and 26.98%; mean 27.02%, median 26.98%. Completed trades were 278, 279, 282, 304, and 316; mean 291.8, median 282.
- Decision: Rejected. The richer state produced consistent but severe losses and high churn across every seed. It did not improve repeatability or ROI. The stable 4-feature model is restored, and reward-only tuning remains excluded until separate validation and code-level state diagnostics are implemented.

## Experiment 6 — stable four-feature validation split

- Status: Complete
- Hypothesis: A chronological validation period can reveal whether the stable four-feature model has repeatable positive behavior before final held-out testing.
- Configuration: AAPL, 5 trials, 20 episodes, seeds 0–4, epsilon 1.0 to 0.05, transaction cost 5 bps, entry bonus 0 bps.
- Change: stable model version 1 with `--validation-fraction 0.15` and `--test-fraction 0.20`.
- Backtest: training 2016-01-04 to 2024-08-15, validation 2024-08-16 to 2025-07-02, final test 2025-07-03 to 2026-11-19.
- Validation outcome: seeds 0, 1, and 5 had 0 trades and 0.000% net return; seeds 2 and 3 had 1 trade each and validation returns of -0.140% and -0.150%, with Sharpe -1.078 and -1.078.
- Test outcome: trial net returns were -0.024%, -0.024%, -0.036%, -0.036%, and -0.024%; mean -0.0288%, median -0.0243%. Sharpe values were -0.934, -0.934, -1.255, -1.255, and -0.934; mean -1.062, median -0.934. Maximum drawdowns were 0.050%, 0.050%, 0.062%, 0.062%, and 0.050%; mean 0.055%, median 0.050%. Completed trades were 1, 1, 2, 2, and 1.
- Decision: Rejected. Validation and test periods were close to flat, negative on average, and not repeatably profitable. No model is promoted for paper trading.

## Experiment 7: pooled entry bonus comparison

- Date: 2026-12-04. Exploratory pooled portfolio backtests on the 51 symbols in `paper_universe.json`, using the latest 250 available sessions, 10 episodes, seeds 20 and 21, 5 bps transaction cost, and chronological 15% validation / 20% test splits.
- Compared a 3 bps training-only entry bonus against a 0 bps baseline, using the same seeds and data. The bonus is not included in validation or test returns.
- Baseline validation returns: -4.768% (79 trades), 0.000% (0 trades). Baseline test returns: -12.748% (144 trades), -0.031% (1 trade).
- Bonus validation returns: -4.563% (79 trades), 0.000% (0 trades). Bonus test returns: -12.421% (144 trades), -0.031% (1 trade).
- Each run retains per-trial models and logs under `runs/run_20261204_185917/` (bonus) and `runs/run_20261204_190622/` (baseline). Summary rows are in the separate `q_learning_pooled_trials.csv`.
- Decision: Neither setting achieved a positive test return, and activity varied greatly across seeds. The small bonus improvement in one trial is not evidence of a repeatable advantage. The active model was not replaced.
- Limitations: This is only two seeds and a short training experiment. The simulator makes decisions throughout each session, assumes equal-weight rebalancing, and closes positions daily; the paper trader runs in 15-minute windows and can hold overnight. The universe was selected using information available after much of the test period, introducing selection bias. These results are not a prediction of paper or live performance.

## Experiment 8: scheduled replay and walk-forward

- Date: 2026-12-04. Added an approximate scheduled-paper simulator using completed bars, next-bar-close fills, a $100 starting account and exposure target, 5 bps per side, no automatic daily liquidation, cash and equal-dollar buy-and-hold baselines. Details and important execution limitations are in the README.
- Expanding walk-forward: 51 current-universe stocks, two 15-session validation windows, two seeds, and three training episodes. Training ends before each validation window; the last 15 sessions are reserved in this run. All four models stayed flat in both validation windows, with 0% returns, versus buy-and-hold of -1.808% and -0.570%. The 0.02 Q-value entry threshold and above-average-volume entry filter made no difference. Four models and results are in `runs/run_20261204_193157/`.
- Previously trained 10-episode candidates replayed from 2026-09-24 through 2026-12-03: seed 20 returned +2.414% with the entry bonus and +2.643% without it; both had 10 completed trades. Seed 21 was flat under both settings. Cash was 0%; buy-and-hold was -1.641%. These are the same already-inspected historical dates, not a fresh holdout. See `runs/run_20261204_193350/`.
- The no-bonus seed-20 replay had 8 losing trades out of 10; five lasted five minutes, and three gross winners became losers after costs. One TSLA weekend trade returned +4.311% net. Across the ten trades, two entered when the cross-sectional 12-bar return was negative (mean trade +2.022%) and eight when positive (mean -0.180%); this sample is too small to infer a market-regime effect.
- The confidence threshold made no difference. The volume filter yielded +4.846% in five trades for the same seed and period, still dominated by the TSLA trade; the other seed remained flat. This is exploratory and not a validated improvement. With 15 bps per side, the unfiltered seed-20 return dropped to +0.832%; see `runs/run_20261204_193408/`.
- Decision: Do not promote any candidate or filter. The reserve period overlaps previous research and the replayed holdout, so a genuinely untouched future period and broader, pre-specified walk-forward experiments are still required. The current universe has survivorship bias; the 5 bps and next-bar-close fills are assumptions, not measured Alpaca execution. The models were trained using the older per-bar/daily-liquidation reward, which does not match the scheduled simulator.
- Earlier artifacts `runs/run_20261204_192741/`, `runs/run_20261204_192951/`, `runs/run_20261204_193049/`, and `runs/run_20261204_193133/` predate final market-close or trade-diagnostic corrections and should not be used for comparison.

## Experiment 9: scheduled-horizon training and turnover control

- Training timestamps are now stored as UTC start and completion times, duration, seed, episodes, and historical training dates in each new model. New walk-forward runs additionally maintain `training.csv` while training is in progress. Existing Experiment 9 models and their `summary.csv` files contain timestamps even if they predate `training.csv`.
- Research ran on 2026-12-04 between 19:54:51 and 20:16:03 UTC. Every run directory retains model files and exact per-model times; an ensemble records each member's times. The independent-seed check in `runs/run_20261204_201438/` has 15 completed training records.
- Added schedule-aware training that uses decision-to-decision next-bar-close returns, overnight moves and position-change costs. It trains each symbol independently, forces a terminal exit for training, and does not model portfolio competition or execution latency. The deployed model and worker are unchanged.
- On three 20-session windows from 2026-07-10 through 2026-10-02, using 51 currently selected stocks, 100 training episodes, and seeds 20-22, a 20-bps training penalty with a 0.1 Q-value entry threshold had nine individual validation returns averaging +0.054%, median +0.155%; five were positive. These windows were already used in research, and this result was selected from multiple comparisons. Results: `runs/run_20261204_195908/`.
- A 40-bps training penalty produced ensemble returns of +10.212%, +0.033%, and 0.000% in those windows, respectively, with 11, 1, and 0 entries. The first included an overnight Ford trade of +7.790% net. At 15 bps execution cost per side, the first window returned +8.194% but the second fell to -0.167% (`runs/run_20261204_201105/` and `runs/run_20261204_201111/`). This small, concentrated sample is not evidence of a robust edge. The original 5-bps results and models are in `runs/run_20261204_200350/`.
- On four earlier 20-session windows from 2026-02-05 through 2026-06-01, the 40-bps ensemble had one small loss, followed by three flat windows; individual models averaged only 0.25 entries per window (`runs/run_20261204_200533/`). A 20-bps penalty likewise produced mostly flat or losing individual runs (`runs/run_20261204_201138/`).
- A further seed check (30-34) on the three later windows found that the unfiltered 40-bps individual models averaged -0.447%, median -0.301%, with four positive results out of 15; most windows traded sparsely (`runs/run_20261204_201438/`). This is not a new time-period holdout.
- Also tested a 10-bps training penalty (`runs/run_20261204_200232/`), a cross-sectional market entry filter (`runs/run_20261204_200103/`), and three rather than five training-only quantile bins per feature (`runs/run_20261204_200822/` and `runs/run_20261204_200946/`). None established consistently positive, active returns across windows and seeds. Entry thresholds, market filtering, volume filtering, and ensembles are research-only and are not enabled in the paper trader.
- Decision: no candidate is promoted. Historical data was repeatedly inspected, the universe was selected using later information, and the simulator assumes fixed transaction costs and next-bar-close fills rather than measured broker executions. A prospective, untouched period, realistic execution monitoring, and repeatability remain necessary. None of these outcomes guarantees future returns.

## User-requested paper experiment

- On 2026-12-04, at the user's request, the local active model was replaced with `runs/run_20261204_200350/fold_1_ensemble.json`, the unfiltered candidate whose exploratory replay returned +10.212% in one historical window. This is not a validated or expected future return.
- The previous active model is archived at `q_learning_model_archive/q_learning_model_before_20261204_200350_20261204T201838Z.json`. The replacement remains marked `paper_ready: false`; existing explicit unvalidated-paper and paper-order safeguards are unchanged.
- This local replacement does not update GitHub Actions until the model is committed and pushed.

## 2026-12-08: baseline audit and research plan

- The original per-bar model uses four causal, within-session return/volatility
  features, five training-quantile bins per feature and the current position:
  up to 1,250 states, with two target-position actions. Missing or tied Q-values
  favor cash. The table uses alpha 0.1, gamma 0.95 and linearly decaying
  epsilon; data are replayed in the same chronological order each episode.
- The reward is the next price return when long, less position-change costs and
  a terminal liquidation cost. Optional entry bonuses are artificial and have
  not demonstrated generalization. Return predictability, state visitation
  and sensitivity to the quantiles are not established by trading frequency.
- The per-bar simulator assumes a fill at the decision bar's close, whereas the
  scheduled simulator uses the following bar's close and may hold overnight.
  Their results and training objectives are not interchangeable. The per-bar
  trade-level accounting needs particular scrutiny because the exit cost is
  deducted from portfolio equity on an ordinary exit.
- Earlier experiments above show the baseline often stays flat, while more
  features and entry bonuses increased turnover and losses; training episodes
  and seed changes did not produce reliable performance. This is compatible
  with sparse state/action coverage and weak signal, but does not establish
  either as the cause. The historic universe is survivorship-biased.
- The source database is available read-only through 2026-12-07 for AAPL,
  MSFT and SPY. Historical periods through early December have already been
  inspected or selected against. There is not enough demonstrably untouched
  future data to make a credible final-test claim. New checks will therefore
  be identified as exploratory validation, not a final holdout.
- Strategy: preserve the existing table, saved models and paper trader; first
  fix demonstrable evaluation errors and add missing risk/trade metrics, then
  compare one isolated training change against the existing algorithm on
  chronological folds and multiple seeds. Reject it if the evidence does not
  support improvement. Use no fabricated reward bonuses and no orders.

## 2026-12-08: counterfactual-update comparison

- Research-only change: for each scheduled market transition, update both
  actions for both possible current positions using the observed price return,
  costs, and the same terminal liquidation rule. This exploits the simulator's
  assumption that the agent's actions do not affect future market prices.
  Update order is shuffled using the seed. The original implementation updates
  the sampled action and position along an epsilon-greedy trajectory.
- Both approaches used the same four features, five bins fitted exclusively to
  each training window, alpha 0.1, gamma 0.95, 10 episodes, a 5-bps training
  cost, and seeds 0, 1, 2. Baseline epsilon decayed from 1.0 to 0.05; the
  candidate updated all four state-action combinations instead. The algorithms
  therefore differ in both coverage and number of updates; this is a comparison
  of procedures, not an isolated causal proof of the effect of coverage.
- AAPL, MSFT, SPY; expanding 60/80/100-session training windows, followed by
  20-session validation windows. Scheduled simulation uses next-bar-close fills
  and allows overnight positions. Entry/exit costs are 5 bps per side in the
  main comparison; cash returns 0%. Open positions are marked to market, with
  no hypothetical final exit cost. The three symbols are not a point-in-time
  selected universe. No candidate was promoted.
- The last 20 sessions, 2026-09-02 through 2026-09-30, were not evaluated in
  this comparison. They have been used in earlier research and cannot be
  represented as a genuinely untouched final test. Other validation dates
  were also previously examined; all results below are exploratory.

| Validation period | Seed | Original return | Counterfactual return | Buy-and-hold | Original max drawdown | Candidate max drawdown |
|---|---:|---:|---:|---:|---:|---:|
| 2026-06-08–07-07 | 0 | -6.892% | -3.974% | -1.947% | 8.95% | 6.45% |
| 2026-06-08–07-07 | 1 | -2.200% | -3.595% | -1.947% | 4.74% | 6.45% |
| 2026-06-08–07-07 | 2 | -2.439% | -3.595% | -1.947% | 5.24% | 6.45% |
| 2026-07-08–08-04 | 0 | -2.005% | -1.761% | +10.776% | 9.08% | 5.51% |
| 2026-07-08–08-04 | 1 | +3.966% | -2.527% | +10.776% | 4.11% | 4.92% |
| 2026-07-08–08-04 | 2 | +5.191% | -1.761% | +10.776% | 3.42% | 5.51% |
| 2026-08-05–09-01 | 0 | +2.699% | +7.509% | +1.618% | 2.20% | 2.62% |
| 2026-08-05–09-01 | 1 | +0.307% | +7.509% | +1.618% | 2.43% | 2.62% |
| 2026-08-05–09-01 | 2 | +5.380% | +4.727% | +1.618% | 2.94% | 4.38% |

- Original: mean +0.445%, median +0.307%, 5/9 positive, 2/9 beat
  buy-and-hold, mean drawdown 4.788%, mean exposure 52.8%.
  Candidate: mean +0.281%, median -1.761%, 3/9 positive, 3/9 beat
  buy-and-hold, mean drawdown 4.988%, mean exposure 62.8%.
  These nine observations are not independent: each fold shares market data
  across seeds, and training windows overlap.
- At 15 bps per side, original mean -5.488%, median -5.906%, 0/9 positive;
  candidate mean -4.672%, median -7.068%, 3/9 positive. Training remained
  at 5 bps. This sensitivity demonstrates why the cost assumption matters,
  not that either cost represents actual broker execution.
- Completed trades per original run ranged 31–49, win rates 27.0–45.2%,
  profit factors 0.51–1.90, and daily Sharpe -6.05–5.17. Candidate ranges:
  32–44 trades, 32.6–43.8% wins, profit factor 0.76–3.38, Sharpe -3.21–7.05.
  These short-window annualized ratios are unstable. Trade profit factors use
  unweighted completed-trade percentage returns, not portfolio cash flows.
- Decision: reject the candidate for model use. Its median return, proportion
  of positive results and average drawdown did not improve, and the profitable
  fold alone is not evidence of generalization. The original trainer, serialized
  model format and paper integration are unchanged. The research script remains
  only to reproduce the rejected comparison.
- Reproduction: `PYTHONPATH=. python experiments/compare_counterfactual.py
  --db /path/to/intraday_5m.sqlite --output /tmp/counterfactual-results.json`.
  This reads the source database but does not place orders or modify the model.
  Rerunning on the same local database reproduced all 36 returns exactly.
  Market data revisions may change later results.

## 2026-12-08: evaluation corrections

- Fixed ordinary per-bar exits: portfolio equity already deducted the exit
  cost, but completed-trade returns did not. Historical win rates and profit
  factors from that simulator can consequently be overstated; portfolio
  returns were unchanged. A zero-price-movement regression test shows the
  original trade lost only 0.05% versus a correct portfolio loss of 0.099975%
  at 5 bps per side.
- Added scheduled annualized return, daily Sharpe, completed-trade win rate and
  profit factor, and portfolio exposure. The existing total return, fill model
  and order logic were not changed. Added a test showing changing future bars
  cannot change earlier feature values. The test does not prove the absence of
  every form of leakage or selection bias.
- The per-bar simulator's same-close fill and daily-liquidated benchmark are
  optimistic and are not comparable to the scheduled simulator's overnight
  benchmark. Pooled per-bar accounting assumes idealized equal-weight
  rebalancing and its market benchmark is not a costed overnight buy-and-hold.
  When prepared rows are separated by missing bars, per-bar training and
  evaluation do not explicitly split the session at the gap; an open position
  may therefore skip an unobserved price move. Results with gaps require a
  separate conservative execution policy before they can be trusted.
  No simulator measures spreads, fill latency, corporate actions or market
  impact. A prospective, locked holdout and independent stocks/regimes remain
  necessary before any deployment or profitability claim.

## 2026-12-08: feature predictive-power investigation

- Added a research-only chronological feature, regime and prediction-horizon
  study. It compares ridge regression and the existing Q entry signal against
  cash, momentum and buy-and-hold, at 5 and 15 bps per side. The active model
  and paper trader were not modified.
- A small within-session diagnostic association for 12-bar return and SMA
  distance appeared across all three validation folds, but uses retrospective
  within-day ranks; it is not an executable signal. Pooled relationships and
  conditional feature importance varied. Regression forecast R² was negative
  in eight of nine fold/horizon comparisons for the original feature set.
- The 15-minute regression was profitable in one fold with just four trades,
  but not in the other two. Q entry signals lost in every fold, seed and
  horizon under the study's forced-exit protocol; this does not represent the
  existing Q policy's adaptive exits. Results are exploratory and the
  complete-case missing-bar filter itself uses future availability.
- See [FEATURE_SIGNAL_REPORT.md](FEATURE_SIGNAL_REPORT.md) for the full
  method, numerical results, execution assumptions, leakage limitations and
  a proposed prospective test. No configuration is promoted.

## 2026-12-08: causal mean-reversion replay

- Added a research-only replay of extreme intraday returns, SMA distance,
  range position and a volatility-filtered reversal rule. Decisions do not
  condition on whether future bars exist: submitted orders and positions are
  carried to the next observed close when data is missing. This is an
  assumed fill model, not measured execution.
- All tested reversal rules lost after 5-bps-per-side costs in each of three
  previously researched walk-forward folds. The 12-bar/60-minute-target rule
  returned -18.71%, -8.13%, -16.56%; at 15 bps per side it returned -41.23%,
  -24.50%, -38.98%. The 60-minute target exits on a subsequent bar, normally
  65 minutes after entry. Results do not establish that all market
  mean-reversion signals are unprofitable.
- The adaptive scheduled Q approximation had one positive result across
  nine fold/seed combinations, none beat buy-and-hold, and all were negative
  at 15 bps per side. No Q-state integration was attempted because the
  tested reversal signal did not generalize after costs.
- See [MEAN_REVERSION_REPORT.md](MEAN_REVERSION_REPORT.md) for causal
  timing, delayed orders, regime and per-symbol results, cost assumptions
  and limitations. No active model or paper integration was changed.

## 2026-12-08: future-return predictability

- Added research-only chronological 15-, 30-, 60- and 120-minute return
  prediction with linear, ridge, logistic, random-forest and gradient-boosting
  models, and zero, pooled-mean, symbol-mean and direction baselines. Training
  labels crossing the validation boundary are purged.
- All feature-valid candidates receive predictions regardless of future bar
  availability. Outcomes use the first observed close at or after the target;
  delayed and censored labels are explicitly counted and described. Delayed
  outcomes are not exact-horizon returns.
- No tested model showed consistent out-of-sample predictive performance.
  Original-feature ridge improved pooled-mean MSE in only 3 of 12
  fold/horizon comparisons. Expanded features did not produce consistent
  improvements. These folds were previously researched and none is a fresh
  final holdout.
- See [RETURN_PREDICTION_REPORT.md](RETURN_PREDICTION_REPORT.md) for results,
  feature and regime analysis, seed comparisons and the distinction between
  prediction and trading. Production models and trading integrations remain
  unchanged.
