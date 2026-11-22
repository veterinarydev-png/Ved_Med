$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
$Python = Join-Path $Server '.venv\Scripts\python.exe'
if (!(Test-Path $Python)) { throw 'Python environment missing. Run scripts/start-dev.ps1 first.' }
Set-Location $Server
$env:PYTHONPATH = $Server
& $Python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Vet med backend tests failed.' }
& $Python -m compileall -q app migrations
if ($LASTEXITCODE -ne 0) { throw 'Python compilation failed.' }
Write-Host 'Vet med API tests and Python compile checks passed.' -ForegroundColor Green
