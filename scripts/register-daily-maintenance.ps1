[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$windowsPrincipal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $windowsPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script from elevated Administrator PowerShell.'
}

$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot 'run-daily-maintenance.ps1'
$policyPath = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
$taskName = 'ASXDataFeed Daily Maintenance'
$backupTask = Get-ScheduledTask -TaskName 'ASXDataFeed Database Backup' -ErrorAction Stop
if ($backupTask.State -eq 'Running') {
    throw 'The database backup is running; retry setup after it completes.'
}

$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    $expectedPath = (Resolve-Path $runner).Path
    $existingAction = @($existing.Actions | Where-Object {
        $_.Execute -match 'powershell(\.exe)?$' -and $_.Arguments -like "*$expectedPath*"
    }).Count -gt 0
    if (-not $existingAction) {
        throw "A different scheduled task already uses the name '$taskName'; it was not replaced."
    }
}

# Place the weekly backup after the update/restart window. Preserve its action,
# principal, and settings while changing only its Sunday trigger.
$backupTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '05:00'
Set-ScheduledTask -TaskName 'ASXDataFeed Database Backup' -Trigger $backupTrigger -ErrorAction Stop | Out-Null

# Configure the documented Windows Update policy: download automatically and
# schedule installation every day at 03:00 in the Windows local time zone.
$null = New-Item -Path $policyPath -Force
New-ItemProperty -Path $policyPath -Name AUOptions -PropertyType DWord -Value 4 -Force | Out-Null
New-ItemProperty -Path $policyPath -Name ScheduledInstallDay -PropertyType DWord -Value 0 -Force | Out-Null
New-ItemProperty -Path $policyPath -Name ScheduledInstallTime -PropertyType DWord -Value 3 -Force | Out-Null

$arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`""
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $root
$daily = New-ScheduledTaskTrigger -Daily -At '04:05'
$startup = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($daily, $startup) -Settings $settings -Principal $principal -Force -ErrorAction Stop | Out-Null

$registered = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
$backupRegistered = Get-ScheduledTask -TaskName 'ASXDataFeed Database Backup' -ErrorAction Stop
$policy = Get-ItemProperty -Path $policyPath
if ($registered.State -eq 'Disabled' -or $policy.AUOptions -ne 4 -or $policy.ScheduledInstallDay -ne 0 -or $policy.ScheduledInstallTime -ne 3) {
    throw 'Windows Update policy or daily maintenance task did not pass verification.'
}

[pscustomobject]@{
    UpdateInstallDailyAt = '03:00 local time'
    MaintenanceTask = $registered.TaskName
    MaintenanceTaskState = $registered.State
    FallbackRestart = '04:05 local time, waits for Windows servicing, market tasks, and backup until 08:00'
    DatabaseBackup = $backupRegistered.TaskName
    DatabaseBackupState = $backupRegistered.State
    DatabaseBackupSchedule = 'Sunday 05:00 local time'
    StartupCheck = 'Enabled; exits if Windows has already restarted after 03:00'
}
