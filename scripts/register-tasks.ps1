[CmdletBinding(SupportsShouldProcess)]
param([string]$TaskName = "ASXDataFeed Daily Ingestion", [string]$RunAt = "19:30")
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Executable = Join-Path $ProjectRoot ".venv\Scripts\asx-data-feed.exe"
if (-not (Test-Path $Executable)) { throw "Run scripts\install.ps1 first." }
$Action = New-ScheduledTaskAction -Execute $Executable -Argument "ingest-daily" -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $RunAt
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 15)
if ($PSCmdlet.ShouldProcess($TaskName, "Register daily ingestion task")) {
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description "Refresh ASX end-of-day prices" -Force | Out-Null
    Write-Host "Registered '$TaskName' for $RunAt local time."
}
