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
if (!(Test-Path $TokenFile)) { throw 'No bootstrap token exists. It may already have been used to create the first administrator.' }
Write-Host 'One-time Vet med first-admin token:' -ForegroundColor Yellow
Get-Content $TokenFile -Raw
Write-Warning 'Use only on the clinic server PC. Do not send this token to other users or store it with routine backups.'
