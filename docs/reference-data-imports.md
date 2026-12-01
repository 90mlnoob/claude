# NSE reference-data imports and historical listing reconciliation

## Scope and safety

The reference-data importers are separate from the bhavcopy pipeline. They do not
update, delete, or rewrite `daily_ohlcv`. Each import stores file SHA-256, an import
run, every raw CSV row, and row-level parse rejections in the reference-data audit
schema. Re-importing an identical completed file is skipped.

`backend/sql/003_reference_data_imports.sql` adds only the import-run and raw-source
provenance tables. Apply it after migrations 001 and 002. Do not rerun the 14-month
bhavcopy backfill to use these importers.

## Official source locations

- [NSE All Reports](https://www.nseindia.com/all-reports): daily CM MII security file,
  surveillance indicator files, full bhavcopy and other daily exchange reports.
- [NSE GSM framework](https://www.nseindia.com/regulations/graded-surveillance-measure):
  explains the stages and restrictions. In particular, GSM Stage III/IV can restrict
  trading to once per week, Monday or the first trading day of the week.
- [NSE surveillance actions](https://www.nseindia.com/regulations/exchange-market-surveillance-actions):
  ASM, GSM, ESM, trade-to-trade and other measures.
- [NSE corporate actions](https://betanseapi.nseindia.com/static/investor-relations/corporate-actions):
  corporate-action notices and record/ex dates where published.
- [NSE market holidays](https://betanseapi.nseindia.com/resources/exchange-communication-holidays):
  exchange holiday calendar. Muhurat and other special sessions must be represented
  as `SPECIAL`, not treated as ordinary weekday sessions.

The NSE public reports page exposes files whose column layouts can change. The
current importer deliberately uses a documented canonical CSV contract rather than
silently guessing undocumented column positions. When a real downloaded NSE file
has a different layout, add and test a source-specific normalizer before importing
it. Never edit the original source file to fit the template; create a normalized copy
and retain the original outside the application database only if licensing permits.

## Canonical CSV contracts

Templates are in `data/templates/`:

- `corporate_actions.csv`: symbol/series/ISIN, action type, announcement/ex/record/
  effective dates, ratio and cash amount. `RATIO_NUMERATOR` and `RATIO_DENOMINATOR`
  are source facts only; the adjustment engine must not infer adjustment semantics
  without an action-type-specific rule and review.
- `surveillance.csv`: status, framework, stage, effective period, frequency and
  permitted weekday. Weekdays use ISO numbering (Monday=1 through Sunday=7) or names.
- `symbol_changes.csv`: old symbol, new symbol, ISIN, series and effective date.
  ISIN is mandatory to avoid matching ticker names alone.
- `trading_calendar.csv`: session date, OPEN/CLOSED/SPECIAL status, session type and
  optional session times.

These templates contain illustrative rows only. Remove/replace examples before use.

## Commands (run from `backend` with the project virtual environment active)

```powershell
# 1. Import current NSE CM MII security master (download the NSE Listed securities file)
python -m app.data.security_master --file "D:\Downloads\NSE_CM_security_DDMMYYYY.csv.gz" --effective-date YYYY-MM-DD --market-board MAINBOARD

# 2. Import official/normalized symbol changes, surveillance and corporate actions
python -m app.data.reference_data --kind symbol-changes --file "D:\MarketData\symbol_changes_normalized.csv"
python -m app.data.reference_data --kind surveillance --file "D:\MarketData\surveillance_normalized.csv"
python -m app.data.reference_data --kind corporate-actions --file "D:\MarketData\corporate_actions_normalized.csv"
python -m app.data.reference_data --kind calendar --file "D:\MarketData\nse_calendar_normalized.csv"

# 3. Reconcile historical bars to effective-dated listings
python -m app.data.reconcile_security_listings

# 4. Produce a SQL-only coverage and data-quality report
python -m app.data.data_quality_report --series EQ
```

The reference-data command is offline: it imports a file supplied by the operator;
it does not scrape NSE pages or invent source values. The `effective-date` argument
for the security master must be the report date in the downloaded filename/content.

## Reconciliation policy

1. Exact ISIN + symbol + series + effective-date matches are preferred.
2. If OHLCV has no ISIN, a symbol/series mapping is inserted only if exactly one
   effective-dated listing matches that bar date.
3. Ambiguous bars remain unmapped; they are never forced onto the latest listing.
4. Existing mappings are not overwritten (`INSERT IGNORE`). Review `mapping_method`
   and `mapping_confidence` before treating the historical universe as fully resolved.
5. A ticker change creates/uses a distinct historical listing version. The old
   listing ends the day before the effective date; the new ticker version begins on
   the effective date. Existing OHLCV values remain untouched.
6. Surveillance events are attached to a specific `listing_id` and effective period.
   A GSM restriction on one stock cannot change another stock's eligibility.

## Corporate-action adjustment safety

The corporate-action importer stores all imported events with
`adjustment_policy='REVIEW_REQUIRED'`. No adjusted prices are generated merely
because an event was imported. Splits, consolidations, bonuses, rights, mergers,
redemptions and dividends require action-specific validation and an approved
adjustment policy before `adjusted_ohlcv` is populated. Raw `daily_ohlcv` remains
immutable.

## Import verification SQL

```sql
SELECT * FROM reference_data_import_runs ORDER BY import_run_id DESC LIMIT 20;
SELECT source_kind, status, COUNT(*) runs
FROM reference_data_import_runs GROUP BY source_kind, status;
SELECT COUNT(*) mapped_bars FROM daily_ohlcv_listing_map;
SELECT COUNT(*) unmapped_bars
FROM daily_ohlcv b LEFT JOIN daily_ohlcv_listing_map m
  ON m.trade_date=b.trade_date AND m.symbol=b.symbol AND m.series=b.series
WHERE m.listing_id IS NULL;
SELECT l.symbol,l.series,s.status_code,s.surveillance_framework,s.surveillance_stage,
       s.effective_from,s.effective_to
FROM security_status_history s JOIN security_listings l ON l.listing_id=s.listing_id
ORDER BY l.symbol,s.effective_from DESC;
```
