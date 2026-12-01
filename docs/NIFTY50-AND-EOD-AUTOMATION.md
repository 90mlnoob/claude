# NIFTY 50 benchmark and automated EOD imports

## Benchmark policy
- Canonical market benchmark: `NIFTY_50`.
- Sector indices are separate comparison series; they do not replace the broad-market benchmark.
- Strategy RS percentile is cross-sectional across the available NSE EQ universe, not a percentile within the NIFTY 50 constituents.
- NIFTY 500 is no longer the default in application/config/indicator calculation paths.

## One-time rebuild after this change
Existing indicator snapshots may contain NIFTY 500 values. Recompute the historical indicator series and strategies once using NIFTY 50:

```powershell
cd D:\projects\MarketScreening\claude-trading-platform\backend
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[data]"
python -m app.data.nse_sector_index_history --help
python -m app.screening.run --benchmark NIFTY_50
```

The screening command without `--start` recomputes all available history through the latest EQ date. This is an indicator/signal rebuild only; it does not redownload OHLCV, run migrations, or alter the security master. Take a database backup before running it.

## Daily automated import
The EOD orchestrator is:

```powershell
python -m app.data.run_eod
```

It:
1. Re-fetches a 10-calendar-day overlap of EQ bhavcopy using the existing PowerNSE downloader and idempotent import.
2. Fetches NIFTY 50 index history via `nselib` and imports it as the canonical benchmark.
3. Fetches all indices returned by `nselib.indices.index_list(index_category="SectoralIndices")`.
4. Runs indicators and strategies for the latest available EQ session only; earlier snapshots are retained for warm-up and the 20-session RS trend comparison.

It intentionally refuses to bootstrap an empty OHLCV database with a large backfill. Complete the initial historical data load first.

## Windows Task Scheduler
From PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install_eod_task.ps1
```

Default schedule: Monday-Friday at 6:30 PM local time. Change the trigger time in the script if NSE data is published later. To remove:

```powershell
.\scripts\remove_eod_task.ps1
```

Run once manually before enabling the scheduled task. Check the Task Scheduler history and application logs after the first scheduled execution.

## Data-source caveat
PowerNSE and nselib depend on upstream NSE site availability and applicable terms. This is not a licensed guaranteed data feed. For unattended production use, confirm that your use complies with provider/exchange terms; a licensed vendor API is preferable if stable SLAs are required.

## Safety
- No database migration is added.
- No security-master import is invoked.
- No historical OHLCV backfill is started automatically.
- Imports use existing audited upsert paths.
