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
