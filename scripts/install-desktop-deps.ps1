param(
    [string]$Registry = ''
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Desktop = Join-Path $Root 'apps\desktop'

if (!(Get-Command node -ErrorAction SilentlyContinue)) { throw 'Node.js is missing. Install Node.js 22 LTS (20.19 or newer, below 23).' }
if (!(Get-Command npm -ErrorAction SilentlyContinue)) { throw 'npm is missing. Install npm 10.x with Node.js.' }
$NodeVersion = [version]((& node -p 'process.versions.node').ToString().Trim())
$NpmVersion = [version]((& npm --version).ToString().Trim())
if ($NodeVersion -lt [version]'20.19.0' -or $NodeVersion -ge [version]'23.0.0') {
    throw "Unsupported Node.js $NodeVersion. Required: >=20.19.0 and <23.0.0."
}
if ($NpmVersion -lt [version]'10.0.0' -or $NpmVersion -ge [version]'11.0.0') {
    throw "Unsupported npm $NpmVersion. Required: >=10.0.0 and <11.0.0."
}

$EffectiveRegistry = if ($Registry) { $Registry } else { (& npm config get registry).Trim() }
Write-Host "Node.js: $NodeVersion | npm: $NpmVersion" -ForegroundColor Cyan
Write-Host "Registry: $EffectiveRegistry" -ForegroundColor Cyan
try {
    Resolve-DnsName -Name ([uri]$EffectiveRegistry).Host -ErrorAction Stop | Out-Null
} catch {
    Write-Warning "DNS lookup for the npm registry failed. Package installation will probably fail until DNS/network access is restored or -Registry points to a reachable approved mirror."
}

Push-Location $Desktop
try {
    if (Test-Path 'package-lock.json') {
        Write-Host 'Installing exact locked dependency versions with npm ci...' -ForegroundColor Cyan
        if ($Registry) { npm ci --registry $Registry --no-audit --no-fund }
        else { npm ci --no-audit --no-fund }
    } else {
        Write-Host 'No package-lock.json exists yet; creating it during npm install...' -ForegroundColor Yellow
        if ($Registry) { npm install --registry $Registry --no-audit --no-fund }
        else { npm install --no-audit --no-fund }
    }
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check DNS, firewall, proxy and registry access.' }

    npm run typecheck
    if ($LASTEXITCODE -ne 0) { throw 'TypeScript type-check failed. Fix the reported diagnostics before bundling.' }

    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Vite production build failed.' }

    Write-Host 'Desktop dependencies, TypeScript type-check and Vite production build all completed successfully.' -ForegroundColor Green
    if (!(Test-Path 'package-lock.json')) { throw 'npm completed without producing package-lock.json; reproducible install cannot be confirmed.' }
} finally {
    Pop-Location
}
