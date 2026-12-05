$ErrorActionPreference = 'Stop'
$envPath = Join-Path $PSScriptRoot '..\.env'
$envPath = [IO.Path]::GetFullPath($envPath)
if (-not (Test-Path -LiteralPath $envPath)) { throw 'Expected the project .env file.' }
$original = [IO.File]::ReadAllText($envPath)
function Set-LocalValue([string]$Text,[string]$Name,[string]$Value) {
  $pattern = '(?m)^' + [regex]::Escape($Name) + '=.*$'
  if ([regex]::IsMatch($Text,$pattern)) {
    return [regex]::Replace($Text,$pattern,[System.Text.RegularExpressions.MatchEvaluator]{param($m) "$Name=$Value"})
  }
  return $Text.TrimEnd() + [Environment]::NewLine + "$Name=$Value" + [Environment]::NewLine
}
function Read-LocalSecret([string]$Prompt) {
  $secure = Read-Host $Prompt -AsSecureString
  if ($secure.Length -eq 0) { return '' }
  $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
  try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
  finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
}
$updated = $original
$abn = Read-LocalSecret 'ABN Lookup web-service GUID (input hidden; Enter to skip)'
if ($abn) { $updated = Set-LocalValue $updated 'ABN_LOOKUP_GUID' $abn }
[IO.File]::WriteAllText($envPath,$updated,[Text.UTF8Encoding]::new($false))
Write-Host 'Local research settings saved. Values were not displayed.'
