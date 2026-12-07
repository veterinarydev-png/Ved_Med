#requires -RunAsAdministrator
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$File,
  [string]$EnvFile = 'apps/server/.env',
  [switch]$ConfirmDestructive
)
$ErrorActionPreference = 'Stop'
if (!$ConfirmDestructive) {
  throw 'Restore is destructive. Stop the VetMed API first, verify the backup, then rerun with -ConfirmDestructive.'
}
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
$Python = Join-Path $Server '.venv\Scripts\python.exe'
if (!(Test-Path $Python)) { throw 'Python environment missing. Run scripts/install-api-task.ps1 first.' }
if (!(Test-Path -LiteralPath $File -PathType Leaf)) { throw "Backup file not found: $File" }
$BackupPath = (Resolve-Path -LiteralPath $File).Path

# Do not restore while the API can still accept writes. This check is intentionally
# conservative and blocks on any listener using the Vet med API port.
$Listeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
if ($Listeners.Count -gt 0) {
  $Owners = ($Listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
  throw "A process is still listening on TCP/8765 (PID: $Owners). Stop the VetMed API/Task Scheduler service and rerun the restore."
}
$ApiTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
if ($ApiTask -and $ApiTask.State -in @('Running', 'Queued')) {
  throw 'The VetMed API scheduled task is still running. Stop it with Stop-ScheduledTask -TaskName ''VetMed API'' and rerun the restore.'
}

$MigrationSecretFile = Join-Path (Join-Path $Root 'secrets') 'database-migration-url.secret'
if (!(Test-Path -LiteralPath $MigrationSecretFile -PathType Leaf)) {
  throw 'The protected migration credential is missing. Refusing to run a destructive PostgreSQL restore with the restricted application account.'
}
$MigrationUrl = (Get-Content -LiteralPath $MigrationSecretFile -Raw).Trim()
if (!$MigrationUrl.StartsWith('postgresql')) { throw 'The protected migration database URL is invalid.' }
$PreviousDatabaseUrl = $env:VETMED_DATABASE_URL
try {
  $env:VETMED_DATABASE_URL = $MigrationUrl
  Set-Location $Server
  & $Python -m app.backup_tool restore --file $BackupPath --confirm-destructive
  if ($LASTEXITCODE -ne 0) { throw 'Restore failed. Keep the server offline and inspect the restore log before restarting.' }
}
finally {
  $env:VETMED_DATABASE_URL = $PreviousDatabaseUrl
  $MigrationUrl = $null
}
Write-Host 'Restore command completed. Keep the API stopped until the database, attachment store and audit chain have been checked.' -ForegroundColor Yellow
