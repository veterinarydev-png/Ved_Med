# Read-only preflight for the GitHub-hosted Windows Server 2025 image.
# The image's existing PostgreSQL 17 instance is preserved; the Vet med test
# installs a second, isolated instance under a different path and service name.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This baseline assertion is restricted to disposable GitHub-hosted runners.'
}
$os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
if ([string]$os.Caption -notmatch 'Windows Server 2025') {
    throw "Expected Windows Server 2025; detected '$($os.Caption)'."
}

$defaultPostgresRoot = Join-Path $env:ProgramFiles 'PostgreSQL\17'
$isolatedPostgresRoot = Join-Path $env:ProgramFiles 'VetMedPostgreSQL17-CI'
if (!(Test-Path -LiteralPath $defaultPostgresRoot -PathType Container)) {
    throw "The runner's original PostgreSQL 17 image directory is missing: $defaultPostgresRoot"
}
if (Test-Path -LiteralPath $isolatedPostgresRoot) {
    throw "The isolated Vet med PostgreSQL directory already exists: $isolatedPostgresRoot"
}

$imageServiceName = 'postgresql-x64-17'
$imageService = Get-Service -Name $imageServiceName -ErrorAction Stop
$imageServiceDetails = Get-CimInstance -ClassName Win32_Service -Filter "Name='$imageServiceName'" -ErrorAction Stop
if ($imageService.Status -ne 'Stopped' -or $imageServiceDetails.StartMode -ne 'Disabled') {
    throw 'The image PostgreSQL 17 service must be stopped and disabled. This script will not stop or reconfigure it.'
}
$imageBinary = Join-Path $defaultPostgresRoot 'bin\pg_ctl.exe'
if ([string]$imageServiceDetails.PathName -notmatch [regex]::Escape($imageBinary)) {
    throw "The preinstalled PostgreSQL 17 service points to an unexpected binary: $($imageServiceDetails.PathName)"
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

$winget = Get-Command winget.exe -ErrorAction SilentlyContinue
if (!$winget) {
    throw 'WinGet is required to download the official PostgreSQL 17 installer on this runner.'
}

Write-Host '[PASS] Windows Server 2025 image baseline verified.' -ForegroundColor Green
Write-Host '[PASS] Original PostgreSQL 17 service is stopped and disabled; it will remain untouched.' -ForegroundColor Green
Write-Host '[PASS] Isolated Vet med PostgreSQL installation path, service name and test ports are available.' -ForegroundColor Green
