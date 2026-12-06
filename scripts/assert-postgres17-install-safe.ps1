# Read-only safety gate: never let the EDB installer mistake an existing
# PostgreSQL 17 installation for an upgrade target.
[CmdletBinding()]
param(
    [string]$ManagedServiceName = 'VetMedPostgreSQL17',
    [string]$PostgresInstallRoot = (Join-Path $env:ProgramFiles 'VetMedPostgreSQL17')
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-OptionalPropertyValue([object]$Object, [string]$Name) {
    $member = $Object.PSObject.Properties[$Name]
    if ($null -eq $member) { return '' }
    return [string]$member.Value
}

$evidence = New-Object System.Collections.Generic.List[string]
$services = @(Get-CimInstance -ClassName Win32_Service -ErrorAction Stop)
foreach ($service in $services) {
    if ($service.Name -ieq $ManagedServiceName) { continue }
    $servicePath = [string]$service.PathName
    if (
        $service.Name -match '(?i)postgresql.*17|postgres.*17' -or
        $servicePath -match '(?i)\\PostgreSQL\\17\\bin\\(?:pg_ctl|postgres)\.exe'
    ) {
        $evidence.Add("service '$($service.Name)' ($servicePath)")
    }
}

$registryRoots = @(
    'HKLM:\SOFTWARE\PostgreSQL\Installations',
    'HKLM:\SOFTWARE\WOW6432Node\PostgreSQL\Installations'
)
foreach ($registryRoot in $registryRoots) {
    if (!(Test-Path -LiteralPath $registryRoot)) { continue }
    foreach ($key in @(Get-ChildItem -LiteralPath $registryRoot -ErrorAction Stop)) {
        $properties = Get-ItemProperty -LiteralPath $key.PSPath -ErrorAction Stop
        $major = 0
        [void][int]::TryParse((Get-OptionalPropertyValue -Object $properties -Name 'VersionMajor'), [ref]$major)
        $version = Get-OptionalPropertyValue -Object $properties -Name 'Version'
        $baseDirectory = Get-OptionalPropertyValue -Object $properties -Name 'Base Directory'
        $serviceId = Get-OptionalPropertyValue -Object $properties -Name 'Service ID'
        if (
            $major -eq 17 -or
            $version -match '^17(?:\.|$)' -or
            $baseDirectory -match '(?i)\\PostgreSQL\\17(?:\\|$)'
        ) {
            if ($serviceId -ine $ManagedServiceName) {
                $evidence.Add("registry installation '$($key.PSChildName)' at '$baseDirectory' (version '$version')")
            }
        }
    }
}

$defaultPostgres17Root = Join-Path $env:ProgramFiles 'PostgreSQL\17'
$targetRoot = [IO.Path]::GetFullPath($PostgresInstallRoot).TrimEnd('\')
$defaultRoot = [IO.Path]::GetFullPath($defaultPostgres17Root).TrimEnd('\')
if (
    (Test-Path -LiteralPath $defaultPostgres17Root -PathType Container) -and
    $targetRoot -ine $defaultRoot
) {
    $evidence.Add("existing default PostgreSQL 17 directory '$defaultPostgres17Root'")
}

if ($evidence.Count -gt 0) {
    $details = ($evidence | Select-Object -Unique) -join '; '
    throw "An unmanaged PostgreSQL 17 installation was detected ($details). To protect that database, Vet med refuses to launch the EDB installer because it may interpret this as an upgrade and ignore the isolated install path."
}

Write-Host '[PASS] No unmanaged PostgreSQL 17 installation conflicts with the Vet med isolated target.' -ForegroundColor Green
