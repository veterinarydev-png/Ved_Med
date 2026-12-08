[CmdletBinding()]
param([switch]$WaitForCopy)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile 'apps/server/.env'
Set-Location $Server
if ($env:VETMED_BOOTSTRAP_TOKEN_FILE) {
  $TokenFile = $env:VETMED_BOOTSTRAP_TOKEN_FILE
  if (![System.IO.Path]::IsPathRooted($TokenFile)) { $TokenFile = Join-Path $Server $TokenFile }
} else {
  $DataDir = if ($env:VETMED_DATA_DIR) { $env:VETMED_DATA_DIR } else { Join-Path $Server 'data' }
  $TokenFile = Join-Path $DataDir 'bootstrap.token'
}
if (!(Test-Path -LiteralPath $TokenFile -PathType Leaf)) {
  Write-Host 'No one-time manager token remains. The clinic may already have its primary administrator.' -ForegroundColor Cyan
  return
}
$Token = (Get-Content -LiteralPath $TokenFile -Raw).Trim()
if ([string]::IsNullOrWhiteSpace($Token)) {
  throw 'The one-time manager token file exists but is empty. Keep the API stopped and inspect the server setup.'
}
Write-Host ''
Write-Host 'ONE-TIME VET MED MANAGER TOKEN' -ForegroundColor Yellow
Write-Host $Token -ForegroundColor White
Write-Warning 'Use this token only on the clinic server PC. Do not send it to other users.'
if ($WaitForCopy) {
  [void](Read-Host 'Copy the token into the Vet med manager setup screen, then press ENTER to continue')
}
