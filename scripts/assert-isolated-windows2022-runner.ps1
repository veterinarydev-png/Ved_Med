# Read-only baseline assertion for the GitHub-hosted Windows Server 2022 image.
# This image carries PostgreSQL 14. Vet med installs PostgreSQL 17 in a separate
# prefix and service, validating supported major-version side-by-side operation.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This baseline assertion is restricted to disposable GitHub-hosted runners.'
}
$os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
if ([string]$os.Caption -notmatch 'Windows Server 2022') {
    throw "Expected Windows Server 2022; detected '$($os.Caption)'."
}

$defaultPostgresRoot = Join-Path $env:ProgramFiles 'PostgreSQL\14'
$isolatedPostgresRoot = Join-Path $env:ProgramFiles 'VetMedPostgreSQL17-CI'
if (!(Test-Path -LiteralPath $defaultPostgresRoot -PathType Container)) {
    throw "The runner's original PostgreSQL 14 image directory is missing: $defaultPostgresRoot"
}
if (Test-Path -LiteralPath $isolatedPostgresRoot) {
    throw "The isolated Vet med PostgreSQL directory already exists: $isolatedPostgresRoot"
}

$imageServiceName = 'postgresql-x64-14'
$imageService = Get-Service -Name $imageServiceName -ErrorAction Stop
$imageServiceDetails = Get-CimInstance -ClassName Win32_Service -Filter "Name='$imageServiceName'" -ErrorAction Stop
if ($imageService.Status -ne 'Stopped' -or $imageServiceDetails.StartMode -ne 'Disabled') {
    throw 'The image PostgreSQL 14 service must be stopped and disabled. This script will not stop or reconfigure it.'
}
$imageBinary = Join-Path $defaultPostgresRoot 'bin\pg_ctl.exe'
if ([string]$imageServiceDetails.PathName -notmatch [regex]::Escape($imageBinary)) {
    throw "The preinstalled PostgreSQL 14 service points to an unexpected binary: $($imageServiceDetails.PathName)"
}

$pg17Service = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
if ($pg17Service -or (Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'PostgreSQL\17'))) {
    throw 'The Windows 2022 runner unexpectedly contains PostgreSQL 17; refusing to run the first-run test on a non-clean PG17 baseline.'
}
$vetMedService = Get-Service -Name 'VetMedPostgreSQL17' -ErrorAction SilentlyContinue
if ($vetMedService) {
    throw 'A VetMedPostgreSQL17 service already exists; refusing to reuse or modify it.'
}
$otherPostgresServices = @(Get-Service -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -match '(?i)postgresql|vetmedpostgres' -and $_.Name -ine $imageServiceName
})
if ($otherPostgresServices.Count -gt 0) {
    $names = ($otherPostgresServices | ForEach-Object { $_.Name }) -join ', '
    throw "Unexpected PostgreSQL services are present: $names"
}

$runningPostgres = @(Get-Process -Name postgres, pg_ctl -ErrorAction SilentlyContinue)
if ($runningPostgres.Count -gt 0) {
    $names = ($runningPostgres | ForEach-Object { "$($_.Name):$($_.Id)" }) -join ', '
    throw "PostgreSQL processes are already running: $names"
}
foreach ($port in @(5432, 5433, 55432)) {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    if ($listeners.Count -gt 0) {
        throw "TCP port $port is occupied; refusing to modify another database instance."
    }
}

$safetyCheck = Join-Path $PSScriptRoot 'assert-postgres17-install-safe.ps1'
if (!(Test-Path -LiteralPath $safetyCheck -PathType Leaf)) {
    throw "PostgreSQL 17 safety helper is missing: $safetyCheck"
}
& $safetyCheck -ManagedServiceName 'VetMedPostgreSQL17' -PostgresInstallRoot $isolatedPostgresRoot

Write-Host '[PASS] Windows Server 2022 image baseline verified.' -ForegroundColor Green
Write-Host '[PASS] Original PostgreSQL 14 service is stopped and disabled; it will remain untouched.' -ForegroundColor Green
Write-Host '[PASS] The packaged EDB downloader verifies the official SHA-256 and Authenticode publisher.' -ForegroundColor Green
