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
# The Windows startup trigger may run before PostgreSQL is ready. Wait for a real DB connection, then verify schema heads read-only. The runtime role cannot apply migrations.
$WaitForDb = @'
import sys, time
from sqlalchemy import create_engine, text
from app.config import DATABASE_URL
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
last_error = None
attempt = 0
while True:
    attempt += 1
    try:
        with engine.connect() as connection:
            connection.execute(text('SELECT 1'))
        print('PostgreSQL is ready.')
        engine.dispose()
        sys.exit(0)
    except Exception as exc:
        last_error = exc
        if attempt == 1 or attempt % 12 == 0:
            print(f'Waiting for PostgreSQL (attempt {attempt}): {last_error}', file=sys.stderr, flush=True)
        time.sleep(5)
'@
& $Python -c $WaitForDb *>> $LogFile
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL is unavailable. Inspect $LogFile" }
$SchemaProbe = @'
from pathlib import Path
from sqlalchemy import create_engine
from app.config import DATABASE_URL
from app.schema_guard import assert_database_schema_current
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
try:
    with engine.connect() as connection:
        assert_database_schema_current(connection, Path.cwd())
finally:
    engine.dispose()
print("Database schema is current.")
'@
& $Python -c $SchemaProbe *>> $LogFile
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
