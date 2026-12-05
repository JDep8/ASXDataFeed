[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$windowsPrincipal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $windowsPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script from elevated Administrator PowerShell.'
}
$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot 'run-market-task.ps1'
$principal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\LOCAL SERVICE' -LogonType ServiceAccount
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 25) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)
$worker = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 1)
# Keep the worker recurring indefinitely and also run it promptly after Windows starts.
$worker.Repetition.Duration = $null
$worker.Repetition.StopAtDurationEnd = $false
$workerTriggers = @($worker, (New-ScheduledTaskTrigger -AtStartup))
$jobs = @(
    @{ Name='ASXDataFeed Market Worker'; Command='sync-worker'; Trigger=$workerTriggers }
    @{ Name='ASXDataFeed Daily Ingestion'; Command='sync-market'; Trigger=(New-ScheduledTaskTrigger -Daily -At '16:30') }
    @{ Name='ASXDataFeed Database Backup'; Command='backup'; Trigger=(New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '04:00') }
)
foreach ($job in $jobs) {
    $arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File ""$runner"" -Command $($job.Command)"
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $root
    Register-ScheduledTask -TaskName $job.Name -Action $action -Trigger $job.Trigger -Settings $settings -Principal $principal -Force -ErrorAction Stop | Out-Null
    $registered = Get-ScheduledTask -TaskName $job.Name -ErrorAction Stop
    if ($registered.State -eq 'Disabled') {
        throw "Scheduled task '$($job.Name)' was registered disabled."
    }
    [pscustomobject]@{ TaskName=$registered.TaskName; State=$registered.State }
}
