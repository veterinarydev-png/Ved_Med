$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
Set-Location $Server
if (!(Test-Path '.venv')) { py -3 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'pip upgrade failed.' }
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw 'Development dependencies installation failed.' }
$env:VETMED_ENV = 'development'
$env:VETMED_DATA_DIR = Join-Path $Server 'data'
$env:VETMED_DATABASE_URL = 'sqlite:///' + (Join-Path $Server 'data\vetmed_dev.db').Replace('\','/')
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
