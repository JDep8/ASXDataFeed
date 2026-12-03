[CmdletBinding(SupportsShouldProcess)]
param([Parameter(Mandatory=$true)][string]$WinSWExecutable)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$SourceExe = (Resolve-Path $WinSWExecutable).Path
$ServiceExe = Join-Path $ProjectRoot "ASXDataFeedService.exe"
$ServiceXml = Join-Path $ProjectRoot "ASXDataFeedService.xml"
$Template = Get-Content (Join-Path $PSScriptRoot "winsw-service.xml.template") -Raw
$EscapedRoot = [System.Security.SecurityElement]::Escape($ProjectRoot)
if ($PSCmdlet.ShouldProcess("ASXDataFeedService", "Install Windows service")) {
    Copy-Item $SourceExe $ServiceExe -Force
    $Template.Replace("__PROJECT_ROOT__", $EscapedRoot) | Set-Content $ServiceXml -Encoding UTF8
    & $ServiceExe install
    & $ServiceExe start
    Write-Host "ASXDataFeedService installed and started on 127.0.0.1."
}
