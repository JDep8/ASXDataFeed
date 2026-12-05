[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$logDirectory = Join-Path $root 'logs'
$null = New-Item -ItemType Directory -Path $logDirectory -Force
$logPath = Join-Path $logDirectory ("maintenance-restart-{0:yyyy-MM-dd}.log" -f (Get-Date))

function Write-MaintenanceLog {
    param([Parameter(Mandatory)][string]$Message)
    Add-Content -LiteralPath $logPath -Value ("{0:yyyy-MM-dd HH:mm:ss zzz} {1}" -f (Get-Date), $Message)
}

$now = Get-Date
$windowStart = $now.Date.AddHours(3)
$restartWindowStart = $now.Date.AddHours(4).AddMinutes(5)
$windowEnd = $now.Date.AddHours(8)

# The task also runs at startup to recognize an update-driven reboot. Only
# perform the fallback restart after the Windows Update installation window.
if ($now -lt $restartWindowStart -or $now -ge $windowEnd) {
    Write-MaintenanceLog 'Outside the restart window; no action taken.'
    exit 0
}

function Get-Blocker {
    $bootTime = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
    if ($bootTime -ge $windowStart) {
        return 'Windows has already restarted since the update window began.'
    }

    $installer = Get-Service -Name TrustedInstaller -ErrorAction SilentlyContinue
    if ($installer -and $installer.Status -eq 'Running') {
        return 'Windows Modules Installer is active.'
    }

    $worker = Get-Process -Name TiWorker, TrustedInstaller -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($worker) {
        return 'A Windows servicing process is active.'
    }

    foreach ($name in @(
        'ASXDataFeed Market Worker',
        'ASXDataFeed Daily Ingestion',
        'ASXDataFeed Database Backup'
    )) {
        try {
            $task = Get-ScheduledTask -TaskName $name -ErrorAction Stop
        } catch {
            return "Cannot verify scheduled task '$name'; restart deferred."
        }
        if ($task.State -eq 'Running' -or $task.State -eq 'Queued') {
            return "Scheduled task '$name' is $($task.State)."
        }
    }

    return $null
}

Write-MaintenanceLog 'Daily maintenance restart check started.'
while ((Get-Date) -lt $windowEnd) {
    $blocker = Get-Blocker
    if (-not $blocker) {
        Write-MaintenanceLog 'No Windows servicing or ASXDataFeed task is active; requesting a graceful restart.'
        & "$env:SystemRoot\System32\shutdown.exe" /r /t 60 /c 'DailyBars maintenance restart'
        if ($LASTEXITCODE -ne 0) {
            Write-MaintenanceLog "Restart request failed with exit code $LASTEXITCODE."
            exit $LASTEXITCODE
        }
        Write-MaintenanceLog 'Restart requested with a 60-second grace period.'
        $cancelRestart = $false
        for ($check = 0; $check -lt 5; $check++) {
            Start-Sleep -Seconds 10
            $lateBlocker = Get-Blocker
            if ($lateBlocker -and $lateBlocker -notlike 'Windows has already restarted*') {
                & "$env:SystemRoot\System32\shutdown.exe" /a
                Write-MaintenanceLog "Restart canceled because $lateBlocker"
                $cancelRestart = $true
                break
            }
        }
        if ($cancelRestart) { Start-Sleep -Seconds 60; continue }
        Start-Sleep -Seconds 10
        exit 0
    }

    if ($blocker -like 'Windows has already restarted*') {
        Write-MaintenanceLog $blocker
        exit 0
    }

    Write-MaintenanceLog "$blocker Waiting 60 seconds before checking again."
    Start-Sleep -Seconds 60
}

Write-MaintenanceLog 'Maintenance window ended while servicing or backup work was active; restart skipped to avoid interruption.'
exit 1
