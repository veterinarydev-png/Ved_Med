# Foreground process used by Windows Task Scheduler to keep the LAN API running.
param([string]$EnvFile = 'apps/server/.env')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
$Python = Join-Path $Server '.venv\Scripts\python.exe'
if (!(Test-Path $Python)) { throw 'Vet med Python environment is missing. Run scripts/install-api-task.ps1 again.' }
if (!$env:VETMED_DATABASE_URL -or !$env:VETMED_DATABASE_URL.StartsWith('postgresql')) {
  throw 'Production multi-device API requires PostgreSQL. Check VETMED_DATABASE_URL in apps/server/.env.'
}
if (!$env:VETMED_DATA_DIR) { $env:VETMED_DATA_DIR = Join-Path $Server 'data' }
$LogDir = Join-Path $env:VETMED_DATA_DIR 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir ("api-{0}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
Get-ChildItem $LogDir -Filter 'api-*.log' -File -ErrorAction SilentlyContinue |
  Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } |
  Remove-Item -Force -ErrorAction SilentlyContinue
Set-Location $Server
"[$(Get-Date -Format o)] Starting Vet med API service" | Out-File -FilePath $LogFile -Encoding utf8
# The Windows startup trigger may run before PostgreSQL is ready. Use a
# committed Python module rather than inline interpreter snippets: Windows PowerShell
# 5.1 can strip nested quotes from native executable arguments, causing the
# service task to exit before Uvicorn binds its port.
& $Python -m app.service_preflight wait-for-db --interval-seconds 5 *>> $LogFile
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL preflight failed. Inspect $LogFile" }
& $Python -m app.service_preflight verify-schema *>> $LogFile
if ($LASTEXITCODE -ne 0) { throw "Database schema is not current. Run the elevated install/update task to apply migrations. Inspect $LogFile" }
$Cert = Join-Path $Server 'certs\vetmed-server.crt.pem'
$Key = Join-Path $Server 'certs\vetmed-server.key.pem'
if ((Test-Path $Cert) -and (Test-Path $Key)) {
  "[$(Get-Date -Format o)] Binding LAN HTTPS on port 8765" | Out-File -FilePath $LogFile -Append -Encoding utf8
  & $Python -m uvicorn app.main:app --host 0.0.0.0 --port 8765 --ssl-certfile $Cert --ssl-keyfile $Key *>> $LogFile
} else {
  "[$(Get-Date -Format o)] TLS certificate missing; binding loopback only (not accessible to other PCs)" | Out-File -FilePath $LogFile -Append -Encoding utf8
  & $Python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 *>> $LogFile
}
exit $LASTEXITCODE
