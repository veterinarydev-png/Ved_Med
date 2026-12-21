param([string]$EnvFile = 'apps/server/.env')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
$EnvPath = Join-Path $Root $EnvFile
if (!(Test-Path $EnvPath)) { throw "Missing $EnvPath. Copy .env.example to apps/server/.env and set secrets." }
Set-Location $Server
if (!(Test-Path '.venv')) { py -3 -m venv .venv }
$Python = Join-Path $Server '.venv\Scripts\python.exe'
& $Python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'pip upgrade failed.' }
& $Python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Vet med runtime dependencies installation failed.' }
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
if ([string]::IsNullOrWhiteSpace($env:VETMED_ENV) -or $env:VETMED_ENV.Trim().ToLowerInvariant() -ne 'production') {
  throw 'scripts/start-server.ps1 is the production server launcher. Set VETMED_ENV=production; use scripts/start-dev.ps1 for local development.'
}
if ([string]::IsNullOrWhiteSpace($env:VETMED_DATABASE_URL) -or !$env:VETMED_DATABASE_URL.StartsWith('postgresql')) {
  throw 'Production server requires a PostgreSQL runtime URL. Do not use SQLite for multi-device clinic operation.'
}
if ([string]::IsNullOrWhiteSpace($env:VETMED_MIGRATION_DATABASE_URL)) {
  throw 'Production startup requires a separate VETMED_MIGRATION_DATABASE_URL. The API runtime account must never run schema migrations.'
}
$RoleProvisioner = Join-Path $PSScriptRoot 'provision-postgres-runtime-role.py'
if (!(Test-Path -LiteralPath $RoleProvisioner -PathType Leaf)) {
  throw "The PostgreSQL runtime-role provisioner is missing: $RoleProvisioner"
}
& $Python $RoleProvisioner
if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL least-privilege runtime-role provisioning/verification failed.' }
& $Python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Database migration failed. Check the protected migration credential and PostgreSQL connectivity.' }
$Cert = Join-Path $Server 'certs\vetmed-server.crt.pem'
$Key = Join-Path $Server 'certs\vetmed-server.key.pem'
if ((Test-Path $Cert) -and (Test-Path $Key)) {
  & $Python -m uvicorn app.main:app --host 0.0.0.0 --port 8765 --ssl-certfile $Cert --ssl-keyfile $Key
} else {
  Write-Warning 'No LAN TLS certificate detected. Binding to loopback only.'
  & $Python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
}
