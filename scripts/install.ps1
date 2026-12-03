[CmdletBinding()]
param([string]$Python = "py")
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
& $Python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
New-Item -ItemType Directory -Force data, logs | Out-Null
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Warning "Edit .env and replace ASX_API_TOKEN before starting the service."
}
Write-Host "Installed. Next: edit .env, then run .\.venv\Scripts\asx-data-feed.exe ingest-history"
