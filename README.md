# Stock trading experiments

The separate [feature-signal report](FEATURE_SIGNAL_REPORT.md) evaluates
chronological predictive relationships and costed baseline strategies. It is
exploratory research, not a deployment recommendation.
The [mean-reversion report](MEAN_REVERSION_REPORT.md) follows up with
decision-time signals and explicit delayed-bar handling.
The [return-prediction report](RETURN_PREDICTION_REPORT.md) compares
chronological forecasts against simple baselines without placing trades.

## Local market-data research snapshots

The research-only dataset builder reads a bounded selection from the existing
SQLite database in a single read-only transaction, including live WAL data. It
does not download data, write to the source database, change the Q-learning
model, or place trades. Install the project requirements first, then run:

```bash
python -m experiments.market_dataset \
  --db /path/to/intraday_5m.sqlite --output /path/to/new-snapshot-directory \
  --symbols AAPL MSFT SPY JPM AVGO --start 2025-01-02 --end 2025-04-02 \
  --publication-lag-seconds 1 \
  --validation-start 2025-03-03T00:00:00Z --validation-end 2025-04-02T00:00:00Z
```

The end session date and validation end are exclusive, and validation
boundaries must include a timezone. The output directory must not already
exist. The source query covers the corresponding UTC date range; its raw
CSV retains all returned rows, including extended-hours bars and recorded
provenance. Source timestamps for selected symbols must be canonical UTC
strings (`YYYY-MM-DDTHH:MM:SS+00:00`); the builder rejects noncanonical
history before applying the date filter rather than silently skipping it.
`dataset.csv` has one row per XNYS scheduled five-minute slot,
including missing slots and invalid bars. It includes a causal, within-session
one-bar return and 15/30/60/120-minute same-session close-to-close labels;
missing, invalid, and outside-session outcomes remain explicitly marked.
Optional fold flags purge training labels reaching the validation boundary
and mark validation labels that do not mature within the validation period.
They do not choose a final holdout or fit a model. `manifest.json` records
assumptions, counts, package versions, and file hashes; its presence indicates
that export completed. A failed export may leave a partial directory, which
must be inspected and handled manually before retrying.

The timestamp is the **start** of a five-minute bar. Availability at bar end
plus the configured publication lag is an assumption, not verified historical
publication timing. Labels use bar closes as statistical references, not
executable fills. The local database lacks reliable historical revision,
publication, feed and corporate-action metadata for many rows; consequently
the snapshot is not certified point-in-time or suitable for claims of trading
profitability. No prices are imputed, missing-slot causes are unknown, and
XNYS is a session proxy rather than a listing or halt calendar. The builder
is in-memory and intended for bounded pilots; profile memory before scaling.
The previously researched dates in the example are not a fresh holdout.

The downloader, corporate-action event store, source reconciliation and
full-universe acquisition remain future work and require provider entitlement
and budget decisions. Do not mix feeds or assume unknown adjustment metadata
means raw. No paid acquisition is authorized by this example.

## Prospective market-data pilot

The separate [prospective pilot report](PROSPECTIVE_DATA_PILOT_REPORT.md)
describes the append-only, research-only IEX minute-bar collector and its
limitations. It uses no production database, does not submit orders, and
does not download historical bars. The pilot subscribes only to MSFT, JPM,
and SPY and requires Python 3.11 or later.

After setting `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` securely in the
environment, use an existing IEX-entitled account; the program does not load
`.env` files or create subscriptions. Check account connection limits first:
a second stream may interfere with another application using the same account.
Run a short, foreground collection:

```bash
mkdir -p research_data
python -m experiments.prospective_bars --db research_data/prospective_iex.sqlite init
python -m experiments.prospective_bars --db research_data/prospective_iex.sqlite collect --seconds 120
python -m experiments.prospective_bars --db research_data/prospective_iex.sqlite report
python -m experiments.prospective_bars --db research_data/prospective_iex.sqlite report --run-id RUN_ID
python -m experiments.prospective_bars --db research_data/prospective_iex.sqlite as-of --at 2026-12-08T21:00:00Z
```

Each bar or update is retained with local frame-receipt time, payload,
quality flags, and duplicate/revision links. The configured feed is IEX;
the streaming message does not provide an adjustment setting, so it is
recorded as `not_provided`, not inferred. `as-of` selects only versions
received by the inclusive UTC cutoff, retaining invalid flags. Run coverage
reports scheduled regular-session intervals without a valid received bar;
an absent IEX bar is not proof of an outage or missing market-wide trade.
No five-minute bars are fabricated. Receipt time is application-level
observation time, not provider publication time, and depends on host clock
accuracy. See the report before using the data for research.

The existing linear-regression script remains available as `train_model.py`.
For a tabular Q-learning experiment, train and evaluate using the local,
read-only five-minute SQLite bars:

```bash
python q_learning.py --symbol AAPL --episodes 200
```

The trainer uses regular-session bars, a chronological date split, and a
training-only feature discretization. Its actions are flat or long (no short
selling); simulated returns deduct a configurable transaction cost of 5 basis
points per position change. By default, it runs five independent trials with
distinct seeds. It creates a UTC-timestamped run directory under
`runs/run_YYYYMMDD_HHMMSS/`, with `run.log`, `analyses.md`, `trials.csv`,
`tuning_advice.md`, `trial_comparison.png`, and one `trial_####/` folder per
trial. Use `--trials` to set the number of runs or `--run-root` to change the
run directory. A single trial saves to `q_learning_model.json` by default and
archives the previous active model in that trial's `model_archive/` folder.
With multiple trials, each model remains in its trial folder and the active
project-level model is not replaced. It reports
held-out net return versus buy-and-hold, completed round-trip trades and
entries/exits, trades per session, exposure, wins/losses, win rate, average
trade outcome, profit factor, and positive/negative sessions. A backtest is
not a guarantee of future performance, and trade frequency alone does not
establish over- or under-trading. Each completed trial appends its parameters
and held-out metrics to the run's CSV (customize with `--trial-log`). The
Sharpe ratio is annualized from daily held-out returns
using a zero risk-free rate; it is a historical risk-adjusted metric, not a
forecast or an accuracy score. The log also compares the learned strategy to a
seeded random flat/long policy and buy-and-hold; the random policy is a simple
reference, not proof of skill. Each row includes notes on interpreting epsilon,
Sharpe, and that trial's baseline results. Epsilon is the training-time
probability of choosing a random action rather than the current best-known
action. There is no universal best value; the default schedule decays from 1.0
to 0.05, configurable with `--epsilon-start` and `--epsilon-end`. Compare
schedules over multiple seeds and validation periods. Backtest decisions are
greedy (no random exploration). During training, the terminal prints progress
approximately every 5% of episodes, including the current episode, exploration
rate, elapsed time, and estimated time remaining.

To test a small training-only entry incentive across the default five seeds,
run `python q_learning.py --entry-bonus-bps 1`. This adds 1 basis point
(0.01%) to training reward only when opening a long position. The held-out
backtest still measures actual market returns after simulated costs, without
the bonus. Compare that run with a zero-bonus run; the bonus may encourage
churn and is not profit. The log records the configured bonus for each trial.

The trainer uses CPU-based tabular Q-learning. Its sequential lookup-table
updates do not benefit from GPU acceleration, so the GPU is not used.

## Scheduled-trader research

Run an expanding-window experiment without replacing the active model:

```bash
python walk_forward.py --db /path/to/intraday_5m.sqlite --start 2026-03-01 --end 2026-11-01 --episodes 3
```

The end date is exclusive. The run saves each model, configuration, per-bar
equity, trade records, and a summary under a new `runs/` directory. It compares
cash, equal-dollar buy-and-hold, the base policy, a 0.02 percentage-point
Q-value entry threshold, and an entry filter requiring current volume at least
the 12-bar average. The two filters are research-only and are not deployed.
The final reserved sessions are not evaluated, but are only truly untouched if
they were also excluded from all earlier research and model selection.

Scheduled summaries include total and annualized return (252 observed sessions
per year), daily-return Sharpe (zero risk-free rate), maximum drawdown,
completed trades, trade win rate, profit factor, and mean bar-sampled portfolio
exposure. Sharpe is reported as zero when daily volatility cannot be estimated.
Trade statistics exclude positions still open at the end; portfolio returns
mark them to market without an assumed liquidation cost. Profit factor uses
unweighted completed-trade percentage returns and is infinite when there are
winners but no losers. Annualizing a short sample can be very misleading.
The single-symbol per-bar benchmark instead buys and sells within each session,
so it is not an overnight buy-and-hold benchmark.

For schedule-aware training with an anti-turnover penalty and an ensemble:

```bash
python walk_forward.py --db /path/to/intraday_5m.sqlite --start 2025-09-01 --end 2026-11-01 --training-mode scheduled --train-sessions 100 --fold-sessions 20 --folds 3 --reserve-sessions 20 --episodes 100 --seeds 20 21 22 --training-cost-bps 40 --cost-bps 5 --entry-edges 0 0.1 0.25 --ensemble
```

Training start, finish, and duration are recorded in each saved model and the
summary. New walk-forward runs also write `training.csv` as training starts and
completes, so an interrupted run can be identified. Timestamps are UTC; the
training date range is recorded separately. Ensemble metadata records every
member's training times and its own creation time.

Scheduled training learns from one symbol at a time using the next-bar-close
fill-to-fill return between decision windows, including overnight moves, and
charges the configured training cost for position changes. A terminal exit is
charged at the end of each symbol's training trajectory. This still does not
train the full concurrent portfolio, model broker fills, or reproduce order
competition. The larger training penalty is a tuning parameter, not the
assumed evaluation cost. `--bins-per-feature` changes the number of quantile
bins fitted to training data; `--min-market-return-pct` optionally filters
entries by the mean recent return of available symbols. Thresholds, volume and
market filters exist only in research: saved Q-table models do not encode them,
and the paper trader is unchanged.

This simulator approximates scheduled starts at even UTC hours and checks at
minutes 0, 5, and 10 while the market is open. It preserves overnight positions,
uses a $100 starting account and exposure target, fills at the next bar's close,
and charges 5 bps on each side by default. Buy-and-hold pays an entry cost and
is marked to market without an assumed exit. It cannot reproduce delayed workflow
starts, IEX coverage, stale bars, order latency, partial fills, market spreads,
corporate actions, outside account activity, or actual broker execution. The
observed end of each session is used as a market-close proxy. Re-run with
`--cost-bps 15` for a simple cost stress test; neither cost is a calibrated fill
model. A current stock universe used in past periods creates survivorship bias.
These comparisons are exploratory, not proof of profitability.

The rejected counterfactual-update experiment can be reproduced without
changing the active model or submitting orders:

```bash
PYTHONPATH=. python experiments/compare_counterfactual.py \
  --db /path/to/intraday_5m.sqlite --output /tmp/counterfactual-results.json
```

It compares two scheduled Q-learning training procedures across three
expanding validation folds and three fixed seeds, with both 5 and 15 bps per
side. The cost is an all-in assumption for fees, spread and slippage, not a
broker-calibrated measurement. See `IMPROVEMENT_LOG.md` for the fixed periods,
the reserved dates, results, and reasons the new update procedure was not
promoted. The experiment is not a final test: its historical periods were
previously researched and its stock selection is not point-in-time.

To run one decision against Alpaca:

1. Install the dependencies in `requirements.txt`.
2. Set `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` in your local environment.
3. Run `python paper_trade.py --model q_learning_model.json` to inspect a
   dry-run decision.
4. For an explicitly approved experiment with an unvalidated model, set
  `PAPER_TRADING_ENABLED=true` and add both `--submit-paper-order` and
  `--allow-unvalidated-paper-model`.

For VS Code debugging, create a workspace-root `.env` file containing
`APCA_API_KEY_ID=your_paper_key` and
`APCA_API_SECRET_KEY=your_paper_secret`, and
`PAPER_TRADING_ENABLED=false`, then select the **Debug paper trader**
configuration. Keep the flag `false` unless you explicitly intend to submit a
paper order. The `.env` file is Git-ignored; never commit or share it.

With the same credentials exported in your environment, run
`python paper_report.py --period 1M` to read paper-account equity, account-level
history, positions, and filled quantities from the latest 100 closed orders.
It never submits orders. The account-level return includes all account activity
and cash flows and is not the return on the bot's $100 exposure target. This
report does not attribute fills to a particular model or calculate round-trip
strategy P&L.

`paper_trade.py` constructs its trading client with Alpaca's paper mode and
requests historical bars from Alpaca's IEX feed, avoiding the SIP data
subscription required by the default feed. IEX market coverage can differ from
SIP. The script has no live-trading option. It defaults to the symbol stored
in the model and a $100 notional limit for a new long position. To close an existing position,
also pass `--manage-existing-position` after confirming that the bot should
manage that symbol's position. Review the model, account, and order details
before submitting; the script evaluates a single decision per run and does
not run continuously.

## Quick start

From the project directory, install dependencies and run a small test:

```powershell
python -m pip install -r requirements.txt
python .\q_learning.py --symbol AAPL --trials 1 --episodes 20
```

This is a smoke test, not enough evidence for future profitability. For a meaningful local comparison, begin with 5–10 trials and at least 200 episodes:

```powershell
python .\q_learning.py --symbol AAPL --trials 5 --episodes 200 --seed 0
```

## Database setup

The trainer is read-only and loads five-minute stock bars from `bars_5m` in an SQLite database. Set `STOCK_DB_PATH` once to the database location:

```powershell
[Environment]::SetEnvironmentVariable("STOCK_DB_PATH", "C:\Users\Jack Attack\Documents\intraday_5m.sqlite", "User")
```

Close and reopen VS Code or the terminal so the persistent value is loaded. The database finder first checks `STOCK_DB_PATH`, then a project-local `intraday_5m.sqlite`, several common local locations, and finally the classroom NAS. Verify access with:

```powershell
python -c "import explore_stocks; print(explore_stocks.DB_PATH)"
```

Do not modify the source database. The scripts open it read-only.

## How episodes, trials, and seeds work

- **Episode:** one complete pass through the training sessions for that trial.
- **Trial:** an independent seeded training run followed by a held-out backtest.
- **Seed:** initializes random epsilon exploration and random-policy baselines.

Trial 1 uses `--seed` unchanged; trial 2 uses seed + 1, and each later trial increments it. For example, `--trials 5 --seed 100` uses seeds 100–104.

Start seed comparisons with 5–10 trials and keep all other settings the same. Compare average and median net return, Sharpe, drawdown, and trade counts rather than selecting only the best seed. Reuse the same seed range when comparing parameter settings. Do not repeatedly tune until one seed looks profitable.

## Current run locations

Every run uses a UTC timestamped folder:

```text
runs/
  run_YYYYMMDD_HHMMSS/
    run.log
    analyses.md
    trial_comparison.png
    tuning_advice.md
    tuning_recommendations.csv
    trials.csv
    trial_0001/
      train.log
      analysis.md
      q_learning_model.json
      model_archive/
      visualizations/
        performance_dashboard.png
        position_and_exposure.png
        README.md
```

A project-level `q_learning_trials.csv` accumulates trial summaries. Use `--trial-log` to send them elsewhere.

## Single-stock and pooled-training commands

Single-stock training:

```powershell
python .\q_learning.py --symbol AAPL --trials 5 --episodes 200 --seed 0
```

Pooled multi-stock training is an experiment, not the default recommendation:

```powershell
python .\q_learning.py --symbols AAPL MSFT RBLX --trials 5 --episodes 200 --seed 0
```

Pooled training uses the same feature bins and Q-table for separate symbol/date sessions. It does not merge bars from different symbols into a fake single timeline. High-volume or high-availability symbols can dominate pooled training, so compare pooled results against separately trained stock models before choosing it.

## Tuning and reward settings

- `--episodes`: number of complete training passes per trial.
- `--trials`: number of independent seeded training runs.
- `--seed`: first seed; later trials increment it.
- `--epsilon-start`: exploration probability for the first episode.
- `--epsilon-end`: exploration probability for the final episode.
- `--cost-bps`: transaction cost per position change, in basis points.
- `--entry-bonus-bps`: training-only flat-to-long entry reward; never added to held-out returns.
- `--model`: project-relative or absolute active-model output for a one-trial run.
- `--run-root`: parent directory for run folders.
- `--trial-log`: optional CSV override.

For a simple tuning workflow:

1. Choose a fixed seed range and run baseline trials.
2. Change one setting at a time.
3. Repeat across the same seed range and held-out period.
4. Compare median/average result, not only the best trial.
5. Re-test in a new held-out period before considering deployment.

The generated `tuning_advice.md` contains rule-based hypotheses, not guaranteed improvements.

## Model archiving

With exactly one trial, the completed model is copied to `q_learning_model.json` as the active model. If that file already existed, the previous file is copied into `trial_0001/model_archive/` before replacement.

With multiple trials, each trial keeps its model inside `trial_####/q_learning_model.json`; the active project-level model is not replaced.

Check the active model status before a one-trial run:

```powershell
Test-Path .\q_learning_model.json
```

`True` means a previous active model will be archived; `False` means no previous model exists.

## Visualizations and trial access

View the latest trial or search the accumulated project CSV:

```powershell
python .\view_trials.py --latest
python .\view_trials.py --trial 1
python .\view_trials.py --search "random flat/long"
python .\view_trials.py --symbol AAPL
python .\view_trials.py --advice
```

Trial visualizations include:

- Cumulative model, buy-and-hold, and random equity curves
- Drawdown
- Daily strategy-return distribution
- Completed trade-return distribution
- Flat/long position history
- Entries by session
- Pooled per-symbol comparison, when applicable

The run-level `trial_comparison.png` compares net return, Sharpe, trades, and drawdown between trials.

## Paper trading

The Alpaca integration is paper-trading only. Install dependencies and set paper credentials:

```powershell
$env:APCA_API_KEY_ID = "your_paper_key"
$env:APCA_API_SECRET_KEY = "your_paper_secret"
python .\paper_trade.py --model q_learning_model.json
```

For VS Code, create a workspace-root `.env` file containing:

```text
APCA_API_KEY_ID=your_paper_key
APCA_API_SECRET_KEY=your_paper_secret
PAPER_TRADING_ENABLED=false
```

The `.env` file is Git-ignored. Every newly trained model has `paper_ready: false` until it is explicitly validated and approved. For an experimental run before validation, use both `--submit-paper-order` and `--allow-unvalidated-paper-model`; this does not change the model's readiness status. Paper submission still requires `PAPER_TRADING_ENABLED=true`. Keep the flag `false` except when you intentionally enable paper orders. The multi-symbol trader only considers the frozen symbols stored in the model and requires a dedicated paper account.

To build a pooled paper universe and train on the local historical database:

```bash
python paper_universe.py --output paper_universe.json
python q_learning.py --symbols-file paper_universe.json --max-sessions 500 --trials 1 --episodes 10 --validation-fraction 0.1 --seed 0
```

The selector intersects active, tradable NYSE/Nasdaq listings with the local database, requires at least $5 per share and $10 million average daily dollar volume across up to 20 recent regular sessions, and excludes obvious funds, ETFs, warrants, and similar instruments by name. Alpaca does not provide a definitive ETF/common-stock classification field, so those name exclusions are heuristic. The generated list is fixed in the trained model; regenerate and retrain to refresh it. `--max-sessions 500` bounds the chronological training window so a pooled experiment does not iterate over the entire 10-year database for every episode. The live trader ranks positive pooled-model signals, limits the account to 10 positions and $100 total market value by default, and manages holdings in the model's universe. New signals are ranked by the model's long-versus-flat Q-value difference; this is a portfolio-selection heuristic, not evidence of expected profit. Use a dedicated paper account for this mode.

The `.github/workflows/paper-trader.yml` workflow runs every two hours on weekdays (UTC). Scheduled runs and manual dispatches stay active for up to 15 minutes and make decisions at most once per newly completed five-minute bar; they exit early if Alpaca reports the market is closed. Scheduled runs submit paper orders when the repository variable `PAPER_TRADING_ENABLED=true`; otherwise they are dry-run. Manual dispatches submit only when `submit_order` is enabled and the repository variable and secrets are configured; select the unvalidated-model option for this experiment. Scheduled submissions allow the unvalidated model. Paper-trading success is not live-trading proof.

The paper trader can buy and later sell the same stock during the same market session when the model changes its target and position management is enabled. It does not force an exit at the end of a 15-minute run or before market close, so positions can remain open overnight. Alpaca's account and order restrictions still apply, and a model signal does not guarantee a fill or a profit.

## Tests and migration

Run the automated tests:

```bash
python -m unittest discover -s tests
```

Move and update older Desktop `tuner_runs` results:

```powershell
python .\migrate_runs.py
```

## Common troubleshooting

- **Cannot find `intraday_5m.sqlite`:** verify `STOCK_DB_PATH`, then reopen the terminal or VS Code.
- **Only one dependency line appears:** rerun from the project directory and ensure `q_learning.py` contains `if __name__ == "__main__": main()` at the end.
- **Old CSV header error:** the implementation can migrate supported old headers, or choose a new `--trial-log` path.
- **No run folder appears:** check that the command included valid arguments and that training did not fail before `create_run_directory()`.
- **No model archive appears:** archives are created only by a one-trial run that replaces an existing active model.

## Interpretation and safety

This program is a historical simulation. Net return, Sharpe, drawdown, and trade counts describe one chronological held-out period and do not establish future profitability. The random baseline and buy-and-hold comparisons are references, not guarantees of skill. Transaction costs, market gaps, position timing, and data quality can materially change results.

## Improvement log

All controlled experiments, code improvements, validation outcomes, and deployment decisions are recorded in `IMPROVEMENT_LOG.md`. Historical backtests remain non-deployment evidence until repeated out-of-sample performance is demonstrated.
