# LEGACY — read-only preflight for the abandoned Windows Server 2022 CI path.
# Retained temporarily for traceability; the active workflow uses Windows Server 2025.
# This script must never uninstall, stop, delete, or reconfigure PostgreSQL.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This baseline assertion is restricted to disposable GitHub-hosted runners.'
}

$os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
if ([string]$os.Caption -notmatch 'Windows Server 2022') {
    throw "Expected Windows Server 2022 for isolated first-run acceptance; detected '$($os.Caption)'."
}

$pg17Root = Join-Path $env:ProgramFiles 'PostgreSQL\17'
if (Test-Path -LiteralPath $pg17Root) {
    throw "PostgreSQL 17 is already present at $pg17Root. Refusing to uninstall or alter the image."
}

$imagePostgres17Service = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
if ($imagePostgres17Service) {
    throw 'The PostgreSQL 17 image service is already registered. Refusing to stop, delete, or uninstall it.'
}

$unexpectedServices = @(Get-Service -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -match '(?i)postgresql|vetmedpostgres' -and
    $_.Name -ine 'postgresql-x64-14'
})
if ($unexpectedServices.Count -gt 0) {
    $names = ($unexpectedServices | ForEach-Object { $_.Name }) -join ', '
    throw "Unexpected PostgreSQL services are present: $names"
}

# Windows Server 2022 runner images currently ship PostgreSQL 14 disabled.
# Verify it is inert and leave its service, files, registry, and data untouched.
$imagePostgres14 = Get-Service -Name 'postgresql-x64-14' -ErrorAction SilentlyContinue
if ($imagePostgres14) {
    $serviceDetails = Get-CimInstance -ClassName Win32_Service -Filter "Name='postgresql-x64-14'" -ErrorAction Stop
    if ($imagePostgres14.Status -ne 'Stopped' -or $serviceDetails.StartMode -ne 'Disabled') {
        throw 'The image PostgreSQL 14 service is not stopped and disabled. Refusing to change it.'
    }
    $servicePath = [Environment]::ExpandEnvironmentVariables([string]$serviceDetails.PathName)
    if ($servicePath -notmatch '(?i)\\PostgreSQL\\14\\') {
        throw "The allowed PostgreSQL 14 service points outside its expected image directory: $servicePath"
    }
}

$runningPostgres = @(Get-Process -Name postgres, pg_ctl -ErrorAction SilentlyContinue)
if ($runningPostgres.Count -gt 0) {
    $names = ($runningPostgres | ForEach-Object { "$($_.Name):$($_.Id)" }) -join ', '
    throw "PostgreSQL processes are already running: $names"
}

foreach ($port in @(5432, 5433, 55432)) {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    if ($listeners.Count -gt 0) {
        throw "TCP port $port is occupied before first-run acceptance; refusing to modify another service."
    }
}

$winget = Get-Command winget.exe -ErrorAction SilentlyContinue
if (!$winget) {
    throw 'WinGet is required by the real PostgreSQL 17 first-run installer but is unavailable.'
}
$inventory = @(& $winget.Source list --id PostgreSQL.PostgreSQL.17 --exact --source winget --accept-source-agreements --disable-interactivity 2>&1)
$inventoryExit = $LASTEXITCODE
$inventoryText = $inventory -join [Environment]::NewLine
if ($inventoryText -match '(?i)PostgreSQL\.PostgreSQL\.17') {
    throw "The image already reports PostgreSQL 17 as installed: $inventoryText"
}
if ($inventoryExit -ne 0 -and $inventoryText -notmatch '(?i)no installed package|no package found|no installed') {
    throw "Could not verify that PostgreSQL 17 is absent from WinGet inventory (exit $inventoryExit): $inventoryText"
}

Write-Host '[PASS] Windows Server 2022 is isolated for PostgreSQL 17 first-run acceptance.' -ForegroundColor Green
Write-Host '[PASS] The preinstalled PostgreSQL 14 service, when present, is stopped and disabled and has not been modified.' -ForegroundColor Green
Write-Host '[PASS] No PostgreSQL 17 service, process, install directory, or occupied database port was found.' -ForegroundColor Green
