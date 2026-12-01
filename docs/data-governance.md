# Data Governance and Provider Plan

## Provider policy

The first adapter must be selected only after confirming access rights, price history depth, symbol coverage, corporate-action treatment, update timing, API limits and whether personal/local analytical use is permitted. NSE's official EOD/historical data product is a clear licensed route. Publicly accessible exchange reports may be useful for prototyping, but public availability is not a blanket redistribution or commercial-use license.

## Required data domains

1. Instrument master: NSE symbol, ISIN, series, listing/delisting dates, SME/mainboard classification, face value and active status.
2. Daily OHLCV: open, high, low, close, volume, turnover, trades where available, session date, source, adjusted/raw state.
3. Corporate actions: splits, bonuses, dividends, rights, mergers/demergers and symbol changes.
4. Fundamentals: quarterly/annual EPS, revenue, net profit, margins, ROE, debt, shares outstanding/float, publication timestamp and consolidated/standalone flag.
5. Indices: Nifty 50, Nifty 500, broad-market indices and sector indices with constituent membership history where available.
6. IPO: issue dates, price band, issue size, listing date, issue type, subscription observations and post-listing OHLCV.
7. Corporate events: results, announcements and other catalysts with event publication timestamps.

## Source hierarchy

- Primary: exchange or authorized/licensed data provider.
- Secondary: issuer filings and official exchange corporate filings for fundamentals/events.
- Research-only fallback: public sources only where terms permit and data quality is explicitly marked.

No scraping of authenticated pages, bypassing controls, or reliance on undocumented endpoints as a production dependency.

## Validation checks

- Unique `(instrument_id, session_date, price_basis)` bar key.
- OHLC invariants: low <= min(open, close) <= max(open, close) <= high; non-negative volume/turnover.
- Session completeness against exchange calendar.
- Detect duplicate, missing, stale and outlier records.
- Corporate-action reconciliation and adjustment-factor audit.
- Symbol/ISIN mapping effective dates.
- Source timestamp and ingestion timestamp retained separately.
- Data-quality report persisted for each ingestion run.

## Licensing controls

Do not redistribute exchange data or expose it to other users unless the relevant license expressly allows it. Keep licensed raw files out of source control and backups in accordance with provider terms. Before any hosted/public deployment, confirm display, storage, derived-data and end-user rights with the provider. NSE publishes a data sharing/usage policy and paid EOD/historical-data product information; consult the current agreement and tariff rather than relying on old price references.

## Implemented NSE cash-market ingestion (local research adapter)

The first adapter uses `PowerNSE`'s `BhavcopyDownloader.download_range(start, end)` interface (PyPI 0.7.0, current as of 2026-11-17). PyPI metadata currently labels its license `MIT` and reports no build provenance; review the package terms and source before installation. It
supports the legacy CM archive and UDiFF CM format; the normalization code stores the
original CSV payload and SHA-256 in `raw_bhavcopy`, and normalized OHLCV rows in
`daily_ohlcv`. `ingestion_runs` records coverage and unavailable weekdays. Loads are
idempotent via SQL upserts. All downstream consumers must query SQL through
`app.data.repository.MarketDataRepository`; there is no CSV/file fallback in the read path.

The initial CLI backfill is 14 calendar months. Weekends are skipped; weekdays where NSE
has no report (typically holidays) are captured as unavailable dates. SME bhavcopy,
corporate actions, point-in-time instrument master and index history remain separate
follow-on ingestion datasets. The community downloader is not an exchange license; check
current NSE terms for local storage, display and redistribution rights.
