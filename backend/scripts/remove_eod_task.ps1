param([string]$TaskName = "IndianMarketIntelligence-EOD")
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Write-Host "Removed scheduled task $TaskName"
