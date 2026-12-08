# Prospective market-data collection pilot

## Status

The research-only pilot was implemented and its separate database initialized
at `research_data/prospective_iex.sqlite`. As of initialization it contains
**0 prospective observations**, **0 historical backfills**, and **0 runs**.
No Alpaca credentials were present in the execution environment, so no live
connection was attempted. Simulated stream messages used in tests are stored
only in temporary test databases and are not counted as real observations.

The live stream has not been validated against an actual account. Account
entitlement, network connectivity, connection limits and actual arrival
quality remain unverified. No subscription was purchased, no orders or
trades were placed, and the production collector and its databases were not
modified.

## Design and scope

- The pilot uses Alpaca's documented `v2/iex` WebSocket endpoint for
  **MSFT, JPM and SPY**, subscribing to both one-minute `bars` and
  `updatedBars`. It uses the existing Alpaca SDK endpoint constant and
  existing calendar infrastructure, but does not import the mutable
  production collector. IEX is a single-exchange feed, not consolidated SIP.
- The [implementation](experiments/prospective_bars.py) is explicitly
  bounded to at most one hour per foreground run. It does not reconnect or
  backfill automatically. Disconnects, authentication errors and incomplete
  subscriptions fail explicitly; an interrupted run is not treated as a
  complete coverage window.
- The pilot store is a distinct SQLite database. It has an application marker,
  refuses existing unrelated databases and symlink paths, and has triggers
  preventing updates or deletes of observations. Run status may be updated.
  These safeguards prevent ordinary accidental overwrites; they are not a
  cryptographic or privileged-user tamper-proof archive.
- Each received observation records the symbol, bar start/end, UTC
  application-level frame-receipt time, provider, feed, adjustment field,
  collection method, original decoded payload, OHLCV, message type, validation
  issues, and relation to prior observations. The stream endpoint identifies
  the configured feed; the message does not independently attest to its feed.
  The stream does not supply an adjustment parameter in its messages, so
  adjustment is recorded as `not_provided`, rather than assumed raw.
- Every arrival is retained. An unchanged payload is linked as a duplicate;
  changed OHLCV, volume-weighted price or trade count is linked as a revision.
  A later return to an earlier value remains a revision and links to the
  earlier duplicate. `b` and `u` channel types are preserved independently
  of these content-based relationships.
- Invalid OHLCV, bad bar timestamps, unexpected symbols or feed mismatches
  are stored and flagged, not silently corrected. Different feeds observed
  for an interval are flagged; their bars are not merged. An unconfirmed
  subscription or a bar received before its stated close is flagged invalid.
- The storage API distinguishes `prospective_stream` and
  `historical_backfill` origins. There is deliberately **no historical
  downloader or import command** in this pilot. A backfill would have its
  actual later receipt time and method recorded; it cannot be substituted
  into a prospective as-of view.

## Missing intervals and as-of behavior

Run coverage is evaluated only for full regular-session minute intervals
between a confirmed subscription and the end of active capture. The
XNYS calendar accounts for holidays, early closes, and daylight saving.
Intervals without valid received bars are reported individually. They may
reflect no eligible IEX trades, halts, subscription or transport gaps, or
other causes; the collector does not infer a cause or fabricate prices.
If the run has no confirmed subscription or no recorded end, coverage is
unmeasurable.

The `as-of` command returns the latest recorded prospective IEX observation
for each interval whose receipt time is at or before the specified cutoff.
It retains invalid flags instead of falling back silently to an earlier
version. A detected local receipt-clock regression blocks as-of output for
the store until investigated. The program does not establish that the clock
was synchronized or correct; a consistently wrong clock can evade that
check.

The stream provides one-minute bars, not the five-minute bars used by the
existing model. The pilot does **not** create a five-minute series. Any
future aggregation must use only constituent versions received by the
research decision time, explicitly preserve missing minutes and revisions,
and record when the derived aggregate became available. A final corrected
five-minute bar must not be retroactively substituted into an earlier
decision.

## What this dataset can and cannot establish

For collected events, the store can establish what this local process
received and recorded, the timestamp assigned when the frame was read by
the application, the configured IEX stream, subsequent observed updates,
and coverage within each confirmed run. Frame receipt time may be delayed by
network or application buffering; multiple messages in one frame share a
receipt time. It is not a provider publication time or a wire-level
timestamp, and its accuracy depends on the local clock.

It cannot establish the market-wide SIP tape, actual broker execution,
provider versions that arrived before collection began or while disconnected,
or unseen late corrections. It cannot certify point-in-time corporate-action
knowledge, symbol membership, historical action adjustments, clock accuracy,
or future strategy profitability. A five-minute backtest also requires a
separately specified causal aggregation and execution model.

Research should keep the database separate from production, monitor host
clock synchronization, audit quality/gaps and feed consistency, freeze
as-of exports, and obtain independently versioned corporate-action and
security-master data before making stronger point-in-time claims.

## Validation and sources

Automated tests exercise append-only behavior, unchanged duplicates, revisions
and reversion, origin/provenance, invalid bars, feed mismatches, missing
intervals, clock regression, as-of cutoffs, protection of unrelated databases,
and a simulated authenticated subscription and failure path.

Alpaca documents [streaming minute and updated bars](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)
and [IEX availability on its basic plan](https://docs.alpaca.markets/us/docs/about-market-data-api).
This documentation is not verification of the account's current entitlement.
