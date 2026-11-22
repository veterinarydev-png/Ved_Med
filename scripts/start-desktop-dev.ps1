param([string]$ApiBaseUrl = 'http://127.0.0.1:8765')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Desktop = Join-Path $Root 'apps\desktop'
if (!(Get-Command npm -ErrorAction SilentlyContinue)) { throw 'Node.js/npm is required.' }
Set-Location $Desktop
$env:VITE_API_BASE_URL = $ApiBaseUrl
if (!(Test-Path 'node_modules')) { npm install; if ($LASTEXITCODE -ne 0) { throw 'npm install failed.' } }
npm run dev
