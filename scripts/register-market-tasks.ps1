[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot 'run-market-task.ps1'
$principal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\LOCAL SERVICE' -LogonType ServiceAccount
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 25)
$worker = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 1)
$worker.Repetition.Duration = $null
$worker.Repetition.StopAtDurationEnd = $false
$jobs = @(
    @{ Name='ASXDataFeed Market Worker'; Command='sync-worker'; Trigger=$worker }
    @{ Name='ASXDataFeed Daily Ingestion'; Command='sync-market'; Trigger=(New-ScheduledTaskTrigger -Daily -At '19:30') }
    @{ Name='ASXDataFeed Database Backup'; Command='backup'; Trigger=(New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '04:00') }
)
foreach ($job in $jobs) {
    $arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File ""$runner"" -Command $($job.Command)"
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $root
    Register-ScheduledTask -TaskName $job.Name -Action $action -Trigger $job.Trigger -Settings $settings -Principal $principal -Force | Out-Null
    Get-ScheduledTask -TaskName $job.Name | Select-Object TaskName,State
}
