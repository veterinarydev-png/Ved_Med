[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$File,
  [string]$EnvFile = 'apps/server/.env'
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
$Python = Join-Path $Server '.venv\Scripts\python.exe'
if (!(Test-Path $Python)) { throw 'Python environment missing. Run scripts/install-api-task.ps1 first.' }
if (!(Test-Path -LiteralPath $File -PathType Leaf)) { throw "Backup file not found: $File" }
$BackupPath = (Resolve-Path -LiteralPath $File).Path
Set-Location $Server
& $Python -m app.backup_tool verify --file $BackupPath
if ($LASTEXITCODE -ne 0) { throw 'Backup verification failed. Do not restore this file.' }
