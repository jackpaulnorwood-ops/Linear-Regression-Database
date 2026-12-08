# Market-data provenance and point-in-time investigation

## Executive findings

The existing database is useful for **qualified exploratory research**, but
its history cannot be certified as the data actually available at each past
decision. Most five-minute rows lack feed or adjustment metadata. Even where
five-minute bars are labeled SIP/raw, they do not necessarily correspond to
the current one-minute rows in the main database. No historical market data
was downloaded for this investigation; no trading behavior or source database
was changed.

The strongest bounded evidence is for **MSFT and JPM, 2025-01-02 through
2025-04-01**: all 4,758 scheduled regular-session five-minute slots per
symbol in the frozen pilot are labeled SIP/raw, and their five-minute values
match the collector database in the inspected range. These are still revised,
retrospectively retrieved data, not verified point-in-time observations.
AAPL, SPY and AVGO in the same pilot have unknown feed and adjustment
throughout their observed regular-session bars and should be treated as
uncertain, not discarded or relabeled.

## Scope and evidence

The inspected source is the shared
`/home/compsci/Desktop/llama/llama_alpaca/intraday/data/intraday_5m.sqlite`
and its separate collector database in the same directory. Reads used
read-only SQLite connections. The pre-existing pilot was frozen on
2026-12-08 at approximately 20:40 UTC. Its file hashes are recorded in its
manifest. Pilot figures below cover regular sessions from 2025-01-02 through
2025-04-01 inclusive. Comparisons against the live databases were made in
later read-only transactions; the two databases are independently maintained,
not an atomic cross-database historical snapshot.

The earlier full-table audit counted 35,368,693 five-minute rows. Of those,
30,017,520 had unknown feed and 29,996,751 had unknown adjustment. That audit
and this investigation used separate transactions on a live database. The
counts describe their respective observation times, not an immutable global
snapshot.

The pilot also has a per-symbol, per-session provenance and coverage CSV,
`pilot_provenance_by_session.csv`, provided alongside this report. Session
counts include missing scheduled slots, not only observed bars.

## How bars entered the database

1. The current [collector](../../../llama/llama_alpaca/intraday/collector_intraday.py)
   calls Alpaca's historical bars API. Its current request helper explicitly
   requests `adjustment=raw`; the stored row records the actual requested or
   fallback feed and `raw`. The configured rolling-history documentation
   describes historical SIP and recent IEX collection. Those settings are
   operational evidence, **not** proof about older metadata-free records.
2. The collector derives five-minute OHLCV from minute bars. It labels a
   five-minute feed and adjustment only when all contributing minutes have
   one consistent non-null value for each field. `source=derived_1m_to_5m`
   identifies an aggregation process; by itself it does not identify a
   vendor or feed, and it does not store a hash of the source minutes.
3. The [merge](../../../llama/llama_alpaca/scripts/merge_intraday_dbs.py)
   copies collector data into the main database using the shared
   [upsert policy](../../../llama/llama_alpaca/intraday/bar_upsert.py).
   Better numerical source priority can replace a worse one. Equal-priority
   minute corrections require matching known feed, adjustment and source;
   equal-priority derived five-minute corrections have a separate same-source
   rule. Five-minute completeness cannot decrease under the current policy.
   The policy preserves some unknown legacy minute rows while accepting
   different collector-derived five-minute rows.
4. Older [one-minute](../../../llama/llama_alpaca/intraday/collector_1m.py),
   [five-minute](../../../llama/llama_alpaca/intraday/collector_5m.py), and
   [minute-driven](../../../llama/llama_alpaca/intraday/minute_collector_5m.py)
   collector code called Alpaca and used `INSERT OR REPLACE` without storing
   feed or adjustment. Their existence demonstrates possible legacy write
   paths, not that any particular current row came from one of them. The
   collector's February 2026 Git history also shows source and priority
   columns before feed/adjustment columns and a less restrictive update path.
   Current source labels are mutable operational metadata, not cryptographic
   proof of origin.
5. The documented November 2026 repair reports 163,805 minute and 356,195
   five-minute **inserted-or-corrected** rows in the main merge. Its counters
   do not distinguish inserts from replacements. Code permits replacements,
   but the present database has no per-row change log from which to prove
   exactly which old values were overwritten, by whom, or when.

The November 2026 verification compared 30 recent SPY/AAPL/NVDA minute bars
with Alpaca IEX/raw and independently reconstructed selected recent bars. It
supports that limited sample, not the entire history or point-in-time status:
[verification report](../../../llama/llama_alpaca/linear_regression_lab/db_healthcheck/verification_2026-11-06/verification_report.md).

### Can metadata be recovered?

- Existing explicit feed/adjustment fields and retained collector records
  provide evidence for specific stored versions. A matching payload between
  the two local databases is corroboration, not independent vendor
  verification or proof of its historical availability.
- Current minute constituent metadata can corroborate an aggregation only if
  the actual OHLCV/count matches the stored five-minute version and the
  constituent provenance is documented. Equality alone does not establish
  who produced an older row or that the version existed at a past decision.
- Logs and collector session checks provide bounded operational evidence, not
  a complete bar-level receipt log. Unknown metadata cannot be promoted merely
  because the current collector uses Alpaca, because one feed looks
  numerically plausible, or because today's API default is `raw`.
- The existing primary-key tables retain a current value per key, not
  immutable historical revisions. Recovering a discarded version requires a
  separately retained dated archive, provider version history, or another
  verifiable source. None was established for the missing historical rows.

## Demonstrated mixing and cross-table inconsistency

The database contains both SIP/raw and IEX/raw five-minute rows for MSFT and
JPM in 2026, and unknown-feed legacy rows coexist with labeled histories.
Feed mixing is therefore real at the dataset level, even though its exact
cause for every row is not known.

In the pilot window, the main and collector five-minute tables had matching
OHLCV for all overlapping stored rows: 6,380 MSFT and 4,910 JPM rows,
including outside-session bars. The collector versions are marked SIP/raw.
However, a separate comparison of overlapping **one-minute** rows in the main
database showed:

| Symbol | Main minutes with unknown feed/adjustment overlapping collector SIP/raw | Exact OHLCV tuple matches | Differing tuples |
|---|---:|---:|---:|
| MSFT | 22,342 | 0 | 22,342 |
| JPM | 20,004 | 0 | 20,004 |

These are exact numeric tuple comparisons; they do not identify which version
is correct or prove why they differ. In these overlaps, collector volumes
were higher in every case. Comparing stored SIP/raw five-minute bars to an
independent aggregation of **current main-database minutes**, restricted to
groups with exactly five stored minutes and `n_1m=5`, produced:

| Symbol and main-minute provenance | Five-minute groups | Exact OHLCV matches |
|---|---:|---:|
| MSFT, all five minutes labeled | 885 | 885 |
| MSFT, at least one minute unknown | 4,702 | 0 |
| JPM, all five minutes labeled | 141 | 141 |
| JPM, at least one minute unknown | 4,670 | 0 |

Within this window the labeled main-minute rows were SIP/raw. Differences
include volume and may include price; they do not by themselves establish
that either historical feed label can be recovered. **Do not combine main
minute data and main five-minute data as if the latter were necessarily
derived from the former.** Preserve both versions and compare matched
provider/feed/adjustment definitions before selecting a series.

## Splits, dividends, and adjustment policy

The current collector requests raw bars, and 5,371,942 rows in the earlier
full scan explicitly recorded raw adjustment. The unknown remainder cannot
be classified globally. Two observed examples are consistent with
unadjusted split discontinuities:

| Symbol / event | Pre-event last five-minute close | Next-session first five-minute open | Recorded metadata |
|---|---:|---:|---|
| NVDA, 10-for-1 on 2024-06-10 | 1,208.42 | 120.34 | Both feed/adjustment unknown |
| AVGO, 10-for-1 on 2024-07-15 | 1,698.62 | 170.185 | Both feed/adjustment unknown |

See NVIDIA's [SEC filing](https://www.sec.gov/Archives/edgar/data/1045810/000104581024000144/nvda-20240607.htm)
and [Broadcom's announcement](https://investors.broadcom.com/news-releases/news-release-details/broadcom-inc-announces-second-quarter-fiscal-year-2024-financial).
The approximate tenfold discontinuities are strong examples of split-like
behavior, not proof of the adjustment basis of all rows. Unhandled overnight
returns across them would look like roughly 90% losses even though share
quantities also changed.

Microsoft declared a [$0.83 cash dividend with 2025-02-20 ex-date](https://news.microsoft.com/source/2024/12/03/microsoft-announces-quarterly-dividend-24/).
The stored SIP/raw MSFT prior-session close was 414.82 and next-session open
was 415.69. The market moved overnight, so that price difference cannot
isolate or prove the dividend effect. A price-only overnight return omits
dividend entitlement; crediting the dividend as cash in addition to using a
dividend-adjusted series can instead double-count it. Same-session labels in
the pilot do not cross the normal overnight ex-date boundary, but that does
not validate the unknown feed, source revisions, or all possible events.

[Alpaca documents](https://docs.alpaca.markets/us/reference/stockbars)
`raw`, `split`, `dividend`, `spin-off`, and `all` adjustments. Its `asof`
parameter controls **symbol mapping**; it is not documented as a historical
bar-revision or adjustment-knowledge cutoff. A current retrospectively
adjusted series can incorporate events not yet effective or known at an
earlier decision. Constant multiplicative adjustments can cancel in some
within-period return ratios, but absolute prices, volume, thresholds,
cross-event features, and fitted transformations may still be affected.

Recommended policy:

1. Store immutable raw bars and their recorded source/feed/retrieval versions.
   Do not relabel unknown data as raw.
2. Store actions as separate versioned events with stable instrument identity,
   type, terms, announced/effective/ex/payable dates, source, and actual
   knowledge/receipt timestamps where available. An announcement date alone
   is not a recorded delivery timestamp; missing history stays unknown.
3. For each decision, construct split-aware features using only event terms
   both known and effective by that time. Keep adjustments and volume basis
   consistent, and flag or exclude cross-event windows when the necessary
   action history is unavailable.
4. In portfolio accounting, apply split share and price changes and record
   dividend entitlement as a receivable at the appropriate ex-date, with
   cash available on the payable date. Handle special corporate actions
   explicitly and avoid double counting.
5. Freeze event and bar versions per experiment; retain a separate
   retrospectively adjusted dataset only if labeled as such. Backfilled
   events lacking historical knowledge times cannot certify causal features.

## Historical availability and revisions

The stored `ts_utc` is the **start of a market-data interval**, not a
publication, network receipt, collection, or revision timestamp. Alpaca
describes [minute bars as left-closed intervals](https://docs.alpaca.markets/us/docs/market-data-faq)
and says [minute bars are emitted after the minute mark and can be updated
after a late trade](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data).
The five-minute collector aggregates minute bars into left-labeled buckets.
Bar close plus one second, used in the pilot, is a modeling assumption; it
does not establish that the specific later-stored OHLCV was available then.

The main bar schemas have no per-row retrieval time, publication time,
revision ID, first-seen time, or append-only version history. Collector
`collector_history_sessions.checked_utc` is a session audit/check clock,
and its `returned_rows`/`changed_rows` are aggregate counts, not a row-level
publication or complete version history. These records are themselves updated
per symbol/session, so they do not preserve every prior check.

For example, the collector recorded MSFT and JPM checks on 2026-11-18 for
the 2025-04-01 session, with before count 0, after count 390, and 390 returned
and changed minute rows. This documents retrospective collection in that
collector, not exact original publication, exact receipt time for each row,
or the first time any copy existed elsewhere. A later historical API response
or an unchanged payload cannot prove what a user saw in 2025. Provider
correction time, former values, past request parameters, and event
knowledge times generally cannot be reconstructed from current tables.

Alpaca's [current corporate-actions documentation](https://docs.alpaca.markets/us/reference/corporateactions-1)
explicitly warns that action availability can lag announcement and that
default quality filtering may omit incomplete actions. Re-querying today
does not establish what that endpoint returned at an old decision time.

## Research suitability classification

These categories are **purpose-specific**; none certifies genuinely
point-in-time historical data.

- **Conditionally reliable for bounded exploratory analysis:** an immutable
  snapshot with explicit consistent provider/feed/adjustment, structurally
  valid bars, measured session coverage and matched underlying data where
  needed. MSFT/JPM pilot five-minute data satisfy the stated metadata and
  coverage checks, and match the collector's five-minute data. Use the
  five-minute series by itself; do not assume main minutes match it.
- **Uncertain:** unknown feed/adjustment, incomplete minute aggregates,
  mixed feed or source versions, missing sessions, unknown corporate actions,
  or unexplained discrepancies. AAPL/SPY/AVGO pilot bars all have unknown
  feed and adjustment. They can support labeled exploratory sensitivity
  analysis with missingness retained, but not verified feed-specific
  inference. SPY is an ETF benchmark, not an individual stock.
- **Unusable for the specific intended inference:** missing or invalid bars
  treated as observed executable prices; windows crossing unhandled splits,
  incompatible adjustment regimes or unknown action boundaries; mixed
  minute/five-minute representations assumed to be the same series; and
  any historical backtest claiming verified historical availability or
  live-executable fills from these unversioned snapshots. Preserve such data
  for investigation instead of deleting it.

Pilot coverage:

| Symbol | Observed regular-session bars | Missing scheduled slots | Feed/adjustment among observed bars | Recommendation |
|---|---:|---:|---|---|
| MSFT | 4,758 | 0 | SIP/raw | Conditional exploratory five-minute series; not point-in-time certified |
| JPM | 4,758 | 0 | SIP/raw | Conditional exploratory five-minute series; one observed bar has four contributing minutes |
| AAPL | 4,677 | 81 | Unknown/unknown | Exploratory only with provenance and gaps explicitly flagged |
| SPY | 4,622 | 136 | Unknown/unknown | Exploratory benchmark only with provenance and gaps explicitly flagged |
| AVGO | 4,680 | 78 | Unknown/unknown | Exploratory only; investigate unknown minute counts and 2024 split |

Each symbol has 61 scheduled sessions in the pilot. AAPL, SPY and AVGO have
no recorded regular-session bars on 2025-03-10; that is an observed gap,
not proof that no trades occurred. The pilot has already been researched
and must not be presented as a fresh final holdout. Beyond this bounded
window, year-level metadata and the previous 2024–2026 calendar audit can
guide screening, but no additional symbol/period is certified by this
investigation. In particular, MSFT/JPM 2026 contain both SIP/raw and
IEX/raw and must be partitioned or reconciled before pooled analysis.

## Practical path forward

No acquisition is authorized or performed by this report.

1. **Separate research storage.** Create an append-only versioned research
   store distinct from both live SQLite databases. Preserve raw payload,
   instrument ID, interval start/end, provider, actual feed, adjustment,
   request parameters and entitlement, source/retrieval timestamps, response
   and revision IDs when supplied, hashes, code and calendar versions.
   Unknown values remain null with explicit quality flags. Conflict records
   retain both old and new values; never overwrite a production bar.
2. **Capture data prospectively.** With approved entitlement and licensing,
   record original bar messages and updates with local receipt timestamps,
   reliable synchronized clocks, replayable sequence/connection metadata,
   and gap/outage indicators. Store corrections as additional versions.
   Availability to a strategy cannot precede receipt and processing. Record
   actual decision-time input snapshots, not only later historical downloads.
3. **Seek historical point-in-time archives.** Evaluate vendor documentation,
   correction/revision history, publication or first-seen timestamps,
   corporate-action knowledge times, identifier mappings, coverage and
   licensing before selecting a source. A backfill fetched today is a
   research snapshot first seen today; it cannot recreate prior availability
   unless independently supported by a dated version archive.
4. **Reconcile without fabricating lineage.** Compare same-feed raw bars,
   independent provider samples and constituent minutes. Keep distinct feed
   versions rather than stitching SIP and IEX without flags. Track absent
   scheduled intervals separately from confirmed no-trade intervals.
5. **Require explicit research gates.** Version calendar, actions and
   universe membership; report per-symbol/per-session provenance, gap and
   mismatch rates; fit all preprocessing on training data; purge overlapping
   labels; retain censored candidates. Test plausible publication delays and
   revision sensitivity. Results based on assumed delays remain approximate.
   Reserve a genuinely new final holdout only after development is frozen.

### Fixable in code versus requiring better evidence

Code can preserve revisions **from the time collection starts**, record
receipt times, calculate checksums, quarantine conflicts, enforce consistent
feeds and action-aware features, track missingness, and prevent fold leakage.
It can also detect today’s inconsistencies and compare historical snapshots.
Code cannot recover unrecorded past publication/receipt times, overwritten
bar versions, undocumented feeds, historical entitlement, or action
knowledge timestamps by inference. Those require retained contemporaneous
archives, an appropriately licensed point-in-time provider, or prospective
collection; where no such evidence exists, uncertainty must remain explicit.
