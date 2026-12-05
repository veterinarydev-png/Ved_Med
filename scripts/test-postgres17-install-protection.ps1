#requires -RunAsAdministrator
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:OS -ne 'Windows_NT') { throw 'This safety test requires Windows.' }
$serviceName = 'postgresql-x64-17'
$originalRoot = Join-Path $env:ProgramFiles 'PostgreSQL\17'
$targetRoot = Join-Path $env:ProgramFiles 'VetMedPostgreSQL17-CI'
$checkScript = Join-Path $PSScriptRoot 'assert-postgres17-install-safe.ps1'

if (!(Test-Path -LiteralPath $checkScript -PathType Leaf)) {
    throw "PostgreSQL isolation safety helper is missing: $checkScript"
}
$serviceBefore = Get-Service -Name $serviceName -ErrorAction Stop
$detailsBefore = Get-CimInstance -ClassName Win32_Service -Filter "Name='$serviceName'" -ErrorAction Stop
if ($serviceBefore.Status -ne 'Stopped' -or $detailsBefore.StartMode -ne 'Disabled') {
    throw 'The original PostgreSQL 17 service must be stopped and disabled before the protection test.'
}
if (!(Test-Path -LiteralPath $originalRoot -PathType Container)) {
    throw "The original PostgreSQL 17 directory is missing: $originalRoot"
}

function Get-RegistrySnapshot {
    $snapshot = @()
    $roots = @(
        'HKLM:\SOFTWARE\PostgreSQL\Installations',
        'HKLM:\SOFTWARE\WOW6432Node\PostgreSQL\Installations'
    )
    foreach ($registryRoot in $roots) {
        if (!(Test-Path -LiteralPath $registryRoot)) { continue }
        foreach ($key in @(Get-ChildItem -LiteralPath $registryRoot -ErrorAction Stop)) {
            $props = Get-ItemProperty -LiteralPath $key.PSPath -ErrorAction Stop
            $values = [ordered]@{ Name = $key.PSChildName }
            foreach ($name in @('Version','VersionMajor','Base Directory','Service ID')) {
                $property = $props.PSObject.Properties[$name]
                $values[$name] = if ($null -eq $property) { '' } else { [string]$property.Value }
            }
            $snapshot += [pscustomobject]$values
        }
    }
    return ConvertTo-Json -InputObject @($snapshot | Sort-Object Name) -Depth 4 -Compress
}

$registrySnapshot = Get-RegistrySnapshot
$blocked = $false
try {
    & $checkScript -ManagedServiceName 'VetMedPostgreSQL17' -PostgresInstallRoot $targetRoot
}
catch {
    if ($_.Exception.Message -notmatch 'unmanaged PostgreSQL 17 installation') { throw }
    $blocked = $true
    Write-Host '[PASS] Existing PostgreSQL 17 was detected and the installer path was blocked.' -ForegroundColor Green
}
if (!$blocked) {
    throw 'The safety helper did not block an existing PostgreSQL 17 installation.'
}

$serviceAfter = Get-Service -Name $serviceName -ErrorAction Stop
$detailsAfter = Get-CimInstance -ClassName Win32_Service -Filter "Name='$serviceName'" -ErrorAction Stop
if (
    $serviceAfter.Status -ne $serviceBefore.Status -or
    $detailsAfter.StartMode -ne $detailsBefore.StartMode -or
    [string]$detailsAfter.PathName -cne [string]$detailsBefore.PathName
) {
    throw 'The existing PostgreSQL 17 Windows service changed during the read-only protection test.'
}
if (!(Test-Path -LiteralPath $originalRoot -PathType Container)) {
    throw 'The original PostgreSQL 17 installation directory disappeared during the protection test.'
}
if ((Get-RegistrySnapshot) -cne $registrySnapshot) {
    throw 'The PostgreSQL installation registry entries changed during the read-only protection test.'
}
if (Test-Path -LiteralPath $targetRoot) {
    throw 'The protection test unexpectedly created the isolated Vet med install path.'
}

Write-Host '[PASS] Original PostgreSQL 17 service, registry registration and install directory remained unchanged.' -ForegroundColor Green
