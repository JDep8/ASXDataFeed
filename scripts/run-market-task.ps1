[CmdletBinding()]
param([ValidateSet('sync-worker','sync-market','backup')][string]$Command = 'sync-worker')
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$log = Join-Path (Get-Location).Path ("logs\market-{0}-{1:yyyy-MM-dd}.log" -f $Command, (Get-Date))
& .\.venv\Scripts\python.exe -m asx_data_feed.cli $Command *>> $log
exit $LASTEXITCODE
