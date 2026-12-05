[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$failures = [System.Collections.Generic.List[string]]::new()
$services = Get-CimInstance Win32_Service -Filter "Name='ASXDataFeedService' OR Name='Cloudflared'"

foreach ($name in @('ASXDataFeedService', 'Cloudflared')) {
    $service = $services | Where-Object Name -eq $name | Select-Object -First 1
    if (-not $service) {
        $failures.Add("Service not installed: $name")
    } elseif ($service.State -ne 'Running' -or $service.StartMode -ne 'Auto') {
        $failures.Add("Service is not running automatically: $name ($($service.State), $($service.StartMode))")
    } else {
        [pscustomobject]@{ Check='Service'; Name=$name; Result='Running / Automatic' }
    }
}

foreach ($name in @(
    'ASXDataFeed Market Worker',
    'ASXDataFeed Daily Ingestion',
    'ASXDataFeed Database Backup'
)) {
    try {
        $task = Get-ScheduledTask -TaskName $name -ErrorAction Stop
        if ($task.State -eq 'Disabled') {
            $failures.Add("Scheduled task is disabled: $name")
        } else {
            if ($name -eq 'ASXDataFeed Market Worker') {
                $hasStartupTrigger = @($task.Triggers | Where-Object {
                    $_.CimClass.CimClassName -eq 'MSFT_TaskBootTrigger'
                }).Count -gt 0
                if (-not $hasStartupTrigger) {
                    $failures.Add('Market worker is missing its Windows startup trigger.')
                }
            }
            $info = Get-ScheduledTaskInfo -TaskName $name -ErrorAction Stop
            [pscustomobject]@{
                Check='Scheduled task'
                Name=$name
                Result=$task.State
                LastResult=$info.LastTaskResult
            }
        }
    } catch {
        $failures.Add("Scheduled task is missing or unreadable: $name")
    }
}

try {
    $health = Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 10
    if ($health.status -ne 'ok') { throw 'Health response is not ok.' }
    [pscustomobject]@{ Check='API health'; Name='127.0.0.1:8000'; Result='ok' }
    $dashboard = (Invoke-WebRequest 'http://127.0.0.1:8000/dashboard' -UseBasicParsing -TimeoutSec 10).Content
    if (-not $dashboard.Contains('Connections at a glance')) {
        throw 'The updated dashboard is not being served.'
    }
    [pscustomobject]@{ Check='Dashboard'; Name='/dashboard'; Result='updated' }
} catch {
    $failures.Add("Local API verification failed: $($_.Exception.Message)")
}

if ($failures.Count) {
    Write-Error ($failures -join [Environment]::NewLine)
    exit 1
}

Write-Host 'All Windows startup checks passed.'
