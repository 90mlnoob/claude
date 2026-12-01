# Phase 1 Research Sources

- NSE paid EOD / historical data product: https://www.nse.in/static/market-data/eod-historical-data-subscription
- NSE data sharing and usage policy: https://nseindia.in/static/market-data/nse-data-policy
- NSE data and information vending products: https://www.nseindia.com/static/nse-data-and-analytics/data-information-vending
- NSE Nifty 500 index overview and constituent context: https://www.nseindia.com/static/products-services/indices-nifty500-index
- NSE Indices overview: https://www.nseindia.in/static/nse-indices

Research note: NSE's data product pages identify EOD/historical and corporate data offerings. The data sharing policy makes permitted use, display, sharing and redistribution subject to the applicable agreement. Provider selection must therefore be based on a written confirmation of intended personal use, local storage, derived calculations and any future hosted display. Do not assume public web availability grants redistribution rights.


## NSE bhavcopy ingestion research (2026-11-17)

- `PowerNSE` repository and archive API: https://github.com/inquilabee/powernse
- Archive implementation documenting legacy and UDiFF CM bhavcopy handling: https://github.com/inquilabee/powernse#readme
- PyPI package version, release and metadata: https://pypi.org/project/powernse/
- NSE current reports and UDiFF format transition: https://www.nseindia.com/all-reports

Community downloader packages are not substitutes for NSE data licensing.

## Security master and listing identity

- NSE, Securities Available for Trading: https://www.nseindia.com/market-data/securities-available-for-trading
  (equity, SME, symbol changes, company-name changes and other security lists).
- NSE, All Reports: https://www.nseindia.com/all-reports
  (daily CM MII security file, surveillance indicators and other cash-market files).
- NSE circular NSE/MSD/60315 (19 January 2024), daily website dissemination of
  `NSE_CM_security_ddmmyyyy.csv.gz` from 5 February 2024:
  https://nsearchives.nseindia.com/content/circulars/MSD60315.pdf
- NSE Data and Reports Download description of securities-master and corporate-action
  report fields: https://www.nseindia.com/static/products-services/equity-market-data-reports-download

The importer currently accepts a locally downloaded official NSE CSV/GZIP file. It does
not scrape undocumented endpoints. Historical status, symbol changes and corporate
actions remain separate importers and are not inferred solely from today's security master.


## NSE reference-data source research (2026-11-19)

- NSE All Reports: https://www.nseindia.com/all-reports
  Current report list includes the CM MII security file, Surveillance Indicator,
  Surveillance Indicator New, full bhavcopy and other cash-market reports.
- NSE circular NSE/MSD/60315 (19 January 2024):
  https://nsearchives.nseindia.com/content/circulars/MSD60315.pdf
  Documents daily website dissemination of the CM MII security file and its filename.
- NSE GSM framework: https://betanseapi.nseindia.com/static/regulations/graded-surveillance-measure
  Describes stage-specific surveillance actions, including once-weekly trading for
  GSM Stage III/IV.
- NSE surveillance actions: https://betanseapi.nseindia.com/regulations/exchange-market-surveillance-actions
- NSE corporate actions: https://betanseapi.nseindia.com/static/investor-relations/corporate-actions
- NSE holidays: https://betanseapi.nseindia.com/resources/exchange-communication-holidays

The reference-data import CLI consumes operator-downloaded files. Its normalized CSV
contract is explicit; raw NSE surveillance/corporate-action layouts must be verified
against the downloaded file before a source-specific normalizer is declared complete.
