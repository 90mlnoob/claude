# Progress logging

The long-running analytics commands now emit timestamped `INFO` logs to the terminal.

- `python -m app.indicators.compute`: reports benchmark loading, snapshot cleanup, streamed OHLCV processing, progress every 25 symbols, database write batches, RS percentile calculation, elapsed time, and final row/symbol totals.
- `python -m app.strategies.compute`: reports history loading, progress every 25 symbols, signal write batches, per-run completion, and elapsed time.
- `python -m app.screening.run`: reports the four pipeline stages (preflight, indicators, strategies, readiness validation), while the indicator and strategy engines emit their detailed progress logs.

The symbol progress is a count rather than a percentage because the pipeline intentionally streams the full result set and does not run an extra full-table count query just to estimate a denominator. Logs are informational only and do not change calculation logic, SQL schema, or stored market/security-master data.

PowerShell examples:

```powershell
python -m app.indicators.compute --series EQ --benchmark NIFTY_500 --end 2026-11-27 2>&1 | Tee-Object -FilePath .\logs\indicators.log
python -m app.strategies.compute --series EQ --end 2026-11-27 2>&1 | Tee-Object -FilePath .\logs\strategies.log
python -m app.screening.run --series EQ --benchmark NIFTY_500 2>&1 | Tee-Object -FilePath .\logs\screening.log
```

Create the log folder once with `New-Item -ItemType Directory -Force .\logs`. The `Tee-Object` commands show progress live and save a copy for later troubleshooting.
