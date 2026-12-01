param(
    [string]$ProjectRoot = "D:\projects\MarketScreening\claude-trading-platform",
    [string]$TaskName = "IndianMarketIntelligence-EOD"
)
$ErrorActionPreference = "Stop"
$Backend = Join-Path $ProjectRoot "backend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Virtualenv Python not found: $Python" }
$Action = New-ScheduledTaskAction -Execute $Python -Argument "-m app.data.run_eod" -WorkingDirectory $Backend
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 6:30PM
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description "Incremental NSE EQ, NIFTY 50 and sector EOD import followed by technical screening" -Force | Out-Null
Write-Host "Registered $TaskName at 6:30 PM on weekdays. Confirm data availability and nselib access before relying on unattended runs."
