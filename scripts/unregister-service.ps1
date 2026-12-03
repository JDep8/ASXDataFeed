[CmdletBinding(SupportsShouldProcess)]
param()
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ServiceExe = Join-Path $ProjectRoot "ASXDataFeedService.exe"
if (-not (Test-Path $ServiceExe)) { throw "Service executable not found." }
if ($PSCmdlet.ShouldProcess("ASXDataFeedService", "Stop and uninstall Windows service")) {
    & $ServiceExe stopwait
    & $ServiceExe uninstall
}
