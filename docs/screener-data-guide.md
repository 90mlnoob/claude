# Screener.in data workflow

## What to export

For each NSE-listed company (or a bulk screen), collect at least:

- NSE code / exchange symbol and industry
- Quarterly sales/revenue, operating profit or EBITDA, net profit and EPS
- Same-quarter-prior-year values or calculated YoY growth for sales, profit and EPS
- Annual EPS / net profit history for at least 3–5 financial years
- ROE, ROCE, debt/equity, interest coverage and operating cash flow
- Shareholding pattern by quarter: promoter %, FII/FPI %, DII %, public %, promoter pledge
- Shares outstanding / equity capital, market capitalization and listing date
- Source report period end AND the date the result became public (announcement/filing date)

The existing CAN SLIM importer uses the normalized CSV schema in `docs/templates/screener_fundamentals_import_template.csv`. Do not fill `reported_date` with the quarter-end date unless that was genuinely the public release date. The date is the point-in-time guard against lookahead bias.

## Screener export and subscription

Screener's documentation says bulk screen-result CSV export is a Premium feature; the current Premium page lists ₹4,999/year. Screener says it does not provide an API. A free account can still be useful for individual research and manual collection, but automated bulk import is much easier with Premium exports. Check the current plan page before purchase because pricing/features can change.

Official references:
- https://support.screener.in/article/28-export-screen-results
- https://www.screener.in/premium/
- https://www.screener.in/features/

Do not automate scraping or bypass access controls. Use exports you are entitled to download and retain their source file/hash for audit.

## Important limitation

A Screener export is generally a current/latest company-data snapshot. It does not automatically give a complete historical point-in-time database of every value as it was known on every historical date. For credible historical CAN SLIM backtests, preserve each export with its download date, result announcement dates and original source. For older historical quarters, we may need exchange filings or a licensed point-in-time fundamentals vendor.
