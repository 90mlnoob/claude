# Security master, listing history and corporate-action model

## Design rules

1. `securities` represents a durable tradable instrument identity, not a ticker string. Different share classes/ISINs are separate securities even when they belong to the same issuer.
2. `security_listings` represents an exchange-specific listing and series (for example NSE CM / EQ, BE, SME). A security may have multiple listings or dated listing versions.
3. Symbols, series, status and trading restrictions are effective-dated. Do not overwrite a previous state when an exchange announces a change.
4. Corporate actions are stored as events. Never rewrite raw `daily_ohlcv` to make old prices look adjusted.
5. `adjusted_ohlcv` is a separately generated analytical view/table. Its adjustment basis and algorithm version must be explicit.
6. A missing bar is not evidence of suspension, delisting or a zero-price session. Eligibility is determined using the exchange calendar plus listing-specific status/restriction history.
7. All source records retain provenance (source, source reference/payload, effective date and import run).

## Table responsibilities

- `securities`: durable instrument identity and descriptive metadata.
- `security_listings`: exchange, segment, symbol, series, ISIN, exchange instrument ID and listing validity interval.
- `security_symbol_history`: explicit ticker rename events; listing validity dates are also maintained on the listing rows.
- `security_status_history`: effective-dated active/suspended/resumed/delisted and surveillance state.
- `security_trading_restrictions`: effective-dated trading frequency, allowed weekday, GSM/ASM or other security-specific restrictions.
- `security_session_overrides`: a one-session exception where the security is or is not tradable.
- `corporate_actions`: split, consolidation, bonus, dividend, rights, merger/demerger, redemption and similar events.
- `trading_calendar`: exchange-wide sessions, holidays and special sessions.
- `daily_ohlcv_listing_map`: maps the already-loaded `(trade_date, symbol, series)` rows to a dated `listing_id`. This bridge keeps the existing 701k+ OHLCV rows and their primary key untouched during this migration.
- `adjusted_ohlcv`: derived bars by listing and adjustment basis (for example `SPLIT_ADJUSTED` or `TOTAL_RETURN`).
- `security_master_import_runs` and `security_master_source_records`: auditable importer runs and original instrument-master records.

## Isolation guarantees

- A restriction is attached to one `listing_id`, not to a global symbol/market setting.
- A status or corporate-action event is attached to one `listing_id` and/or `security_id`.
- No migration updates or deletes rows in `daily_ohlcv`.
- No adjustment is applied to raw prices. Adjusted bars are regenerated only for affected listings and dates, with an algorithm version.
- A BE or GSM restriction does not automatically exclude unrelated EQ listings.
- The primary strategy universe remains NSE CM / EQ. BE, SME, partly-paid and preference-share instruments are tracked separately and admitted only by explicit universe configuration.

## Mapping the existing history

The current normalized bar key is `(trade_date, symbol, series)`. During security-master import, create a listing version for each effective-dated symbol/series/ISIN identity. Then populate `daily_ohlcv_listing_map` by matching each historical bar to the listing whose validity interval contains `trade_date` and whose exchange, segment, symbol and series match. ISIN and exchange instrument ID are additional validation fields, not reasons to silently guess a mapping.

**This mapping is not a prerequisite for technical indicators or technical screening.** Those engines read `daily_ohlcv` directly using `symbol + series`. The bridge is reserved for identity-sensitive workflows such as corporate actions, surveillance/status history, portfolio attribution and point-in-time universe research. Incomplete mapping coverage must not block the technical-first screening pipeline.

If more than one listing matches, or no listing matches, do not force a mapping. Record it as an unresolved identity issue for manual/source-backed reconciliation. This avoids incorrectly joining a ticker after a rename or ISIN change.

## Corporate-action adjustment policy

- Preserve exchange-reported `daily_ohlcv` exactly as ingested.
- Store announcement, ex, record and effective dates separately.
- Store split/consolidation/bonus ratios as numerator and denominator, not a floating-point text description.
- Store dividends as cash amounts with currency and event status.
- Rebuild only the affected security's adjusted history when a confirmed event or correction changes its adjustment factors.
- Keep split-adjusted price history separate from total-return history. Do not mix the two in Minervini/Weinstein price rules without an explicit strategy contract.
- A corporate action must not change any other security's bars or indicators.

## Known examples for regression tests

- SHEKHAWATI / former SPYL: ticker history and a 10:1 consolidation are separate events; its BE series and trading state are listing-specific.
- AARTISURF: EQ, temporary E1 and redeemed P1 are separate series/listing histories; P1 redemption must not deactivate EQ.
- MASKINVEST: GSM Stage III and Monday-only trading are time-bounded restrictions on its listing, not a market-wide calendar rule.

These examples are user-provided investigation notes. Before loading them as production reference data, verify effective dates and source documents against official exchange/company records. Do not hardcode these examples as universal logic.

## Migration safety

Apply `backend/sql/002_security_master_and_events.sql` once after `001_market_data.sql`. It creates new tables only. It does not drop, truncate, update or re-key existing OHLCV records. The migration does not import security master, surveillance or corporate-action data; those importers are the next implementation step.
