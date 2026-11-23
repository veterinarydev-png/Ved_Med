# Generate and validate apps/desktop/package-lock.json.
[CmdletBinding()]
param([string]$Registry = '')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Desktop = Join-Path $Root 'apps\desktop'
$PackageJson = Join-Path $Desktop 'package.json'
$LockFile = Join-Path $Desktop 'package-lock.json'
if (!(Test-Path $PackageJson)) { throw "Missing $PackageJson" }
$NodeVersion = [version]((& node -p 'process.versions.node').ToString().Trim())
$NpmVersion = (& npm --version).ToString().Trim()
if ($NodeVersion -lt [version]'20.19.0' -or $NodeVersion -ge [version]'23.0.0') { throw 'Use Node.js 22.x.' }
if ($NpmVersion -ne '10.9.2') { throw 'Use npm 10.9.2.' }
Push-Location $Desktop
try {
    if ($Registry) { npm install --package-lock-only --ignore-scripts --no-audit --no-fund --registry $Registry }
    else { npm install --package-lock-only --ignore-scripts --no-audit --no-fund }
    if ($LASTEXITCODE -ne 0 -or !(Test-Path $LockFile)) { throw 'Lockfile generation failed; check npm registry/network.' }
    $Pkg = Get-Content $PackageJson -Raw | ConvertFrom-Json
    $Lock = Get-Content $LockFile -Raw | ConvertFrom-Json
    $RootPackageProperty = $Lock.packages.PSObject.Properties | Where-Object { $_.Name -ceq '' } | Select-Object -First 1
    if ($Lock.lockfileVersion -ne 3 -or $Lock.version -ne $Pkg.version -or !$RootPackageProperty -or $RootPackageProperty.Value.version -ne $Pkg.version) { throw 'Lockfile/package version mismatch.' }
    if ($Registry) { npm ci --no-audit --no-fund --registry $Registry } else { npm ci --no-audit --no-fund }
    if ($LASTEXITCODE -ne 0) { throw 'npm ci failed.' }
    npm run typecheck
    if ($LASTEXITCODE -ne 0) { throw 'TypeScript type-check failed.' }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Vite build failed.' }
    Write-Host '[PASS] Lockfile, npm ci, TypeScript and Vite.' -ForegroundColor Green
    Write-Host 'Commit apps/desktop/package-lock.json.' -ForegroundColor Cyan
} finally { Pop-Location }
