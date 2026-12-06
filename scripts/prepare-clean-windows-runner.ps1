# LEGACY — intentionally not called by the current Windows workflow.
# Retained temporarily for traceability. Do not run: the current workflow uses
# a Windows Server 2022 image and a read-only PostgreSQL baseline assertion.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This cleanup is restricted to disposable GitHub-hosted runners.'
}

$runnerPostgresRoot = [System.IO.Path]::GetFullPath(
    (Join-Path $env:ProgramFiles 'PostgreSQL\17')
).TrimEnd('\')

$cleanupStartedAt = Get-Date

function Get-ImagePostgresUninstallerProcesses {
    @(
        Get-CimInstance -ClassName Win32_Process -ErrorAction Stop | Where-Object {
            $executablePath = [string]$_.ExecutablePath
            $isInsideImageDirectory = $false
            if ($executablePath) {
                $fullExecutablePath = [System.IO.Path]::GetFullPath($executablePath)
                $isInsideImageDirectory = $fullExecutablePath.StartsWith(
                    $runnerPostgresRoot + '\',
                    [System.StringComparison]::OrdinalIgnoreCase
                )
            }

            # EDB's self-extracting uninstaller may run from %TEMP% under a
            # generated _uninstall*.000 name after WinGet has returned.
            $isRecentEdbUninstaller = $false
            if ([string]$_.Name -match '(?i)^_uninstall.*\.000$' -and $_.CreationDate) {
                try {
                    $createdAt = [datetime]$_.CreationDate
                    $isRecentEdbUninstaller = $createdAt -ge $cleanupStartedAt
                } catch { }
            }
            $isInsideImageDirectory -or $isRecentEdbUninstaller
        }
    )
}

# The image-provided package uses this exact service name. Do not remove a
# different PostgreSQL service or adopt a cluster belonging to another install.
$imageServiceName = 'postgresql-x64-17'
$managedService = Get-Service -Name 'VetMedPostgreSQL17' -ErrorAction SilentlyContinue
if ($managedService) {
    throw 'Unexpected VetMedPostgreSQL17 service exists before first-run setup; refusing to remove a Vet med-managed database.'
}

$winget = (Get-Command winget.exe -ErrorAction Stop).Source
$inventory = @(& $winget list --id PostgreSQL.PostgreSQL.17 --exact --source winget --accept-source-agreements --disable-interactivity 2>&1)
$inventoryExit = $LASTEXITCODE
$inventoryText = $inventory -join [Environment]::NewLine
if ($inventoryText -match '(?i)PostgreSQL\.PostgreSQL\.17') {
    Write-Host '[INFO] Removing the PostgreSQL 17 package installed in the hosted runner image.'
    $uninstallOutput = @(& $winget uninstall --id PostgreSQL.PostgreSQL.17 --exact --source winget --scope machine --silent --accept-source-agreements --disable-interactivity 2>&1)
    $uninstallExit = $LASTEXITCODE
    Write-Host ($uninstallOutput -join [Environment]::NewLine)
    if ($uninstallExit -ne 0) {
        throw "WinGet could not remove the image-provided PostgreSQL package (exit $uninstallExit): $($uninstallOutput -join ' ')"
    }

    # Wait for the detached EDB uninstaller to finish before validating/removing files.
    $uninstallerDeadline = [DateTime]::UtcNow.AddMinutes(3)
    do {
        $pendingUninstallers = @(Get-ImagePostgresUninstallerProcesses)
        if ($pendingUninstallers.Count -eq 0) { break }
        $pendingNames = ($pendingUninstallers | ForEach-Object { "$($_.Name):$($_.ProcessId)" }) -join ', '
        Write-Host "[INFO] Waiting for PostgreSQL uninstaller process(es): $pendingNames"
        Start-Sleep -Seconds 3
    } while ([DateTime]::UtcNow -lt $uninstallerDeadline)

    if ($pendingUninstallers.Count -gt 0) {
        $pendingNames = ($pendingUninstallers | ForEach-Object { "$($_.Name):$($_.ProcessId)" }) -join ', '
        throw "The image PostgreSQL uninstaller is still active after 3 minutes: $pendingNames"
    }
} elseif ($inventoryExit -ne 0 -and $inventoryText -notmatch '(?i)no installed package|no package found|no installed') {
    throw "Could not determine whether PostgreSQL 17 is preinstalled (WinGet exit $inventoryExit): $inventoryText"
}

# WinGet's EDB uninstaller may leave the stopped Windows service registration
# behind. Delete it only when its executable path is inside the exact image-owned
# PostgreSQL 17 directory. A service with an unrelated path is never touched.
$imageService = Get-CimInstance -ClassName Win32_Service -Filter "Name='$imageServiceName'" -ErrorAction SilentlyContinue
if ($imageService) {
    $servicePath = [Environment]::ExpandEnvironmentVariables([string]$imageService.PathName)
    if (
        [string]::IsNullOrWhiteSpace($servicePath) -or
        $servicePath.IndexOf($runnerPostgresRoot, [System.StringComparison]::OrdinalIgnoreCase) -lt 0
    ) {
        throw "The $imageServiceName service does not point inside the hosted image PostgreSQL directory; refusing to delete it."
    }

    $service = Get-Service -Name $imageServiceName -ErrorAction Stop
    if ($service.Status -ne 'Stopped') {
        Stop-Service -Name $imageServiceName -Force -ErrorAction Stop
        (Get-Service -Name $imageServiceName -ErrorAction Stop).WaitForStatus(
            [System.ServiceProcess.ServiceControllerStatus]::Stopped,
            [TimeSpan]::FromSeconds(30)
        )
    }

    & sc.exe delete $imageServiceName | Out-Host
    $deleteExit = $LASTEXITCODE
    if ($deleteExit -ne 0 -and $deleteExit -ne 1072) {
        throw "Could not unregister the stopped image-owned PostgreSQL service (sc.exe exit $deleteExit)."
    }

    $serviceDeadline = [DateTime]::UtcNow.AddSeconds(30)
    do {
        $remainingService = Get-Service -Name $imageServiceName -ErrorAction SilentlyContinue
        if (!$remainingService) { break }
        Start-Sleep -Seconds 1
    } while ([DateTime]::UtcNow -lt $serviceDeadline)

    if (Get-Service -Name $imageServiceName -ErrorAction SilentlyContinue) {
        throw "Image-owned PostgreSQL service $imageServiceName is still registered after deletion."
    }
}

# Wait for PostgreSQL child processes to exit after stopping/removing the service.
$processDeadline = [DateTime]::UtcNow.AddSeconds(30)
do {
    $runningPostgres = @(Get-Process -Name postgres, pg_ctl -ErrorAction SilentlyContinue)
    if ($runningPostgres.Count -eq 0) { break }
    Start-Sleep -Seconds 1
} while ([DateTime]::UtcNow -lt $processDeadline)

if ($runningPostgres.Count -gt 0) {
    $processNames = ($runningPostgres | ForEach-Object { "$($_.Name):$($_.Id)" }) -join ', '
    throw "PostgreSQL processes remain active; refusing to remove an in-use database: $processNames"
}

foreach ($port in @(5432, 5433, 55432)) {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    if ($listeners.Count -gt 0) {
        throw "TCP port $port is still listening; refusing to alter an existing database service."
    }
}

$otherPostgresServices = @(Get-Service -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -match '(?i)postgresql' -and $_.Name -ne $imageServiceName
})
if ($otherPostgresServices.Count -gt 0) {
    $names = ($otherPostgresServices | ForEach-Object { $_.Name }) -join ', '
    throw "Other PostgreSQL services exist on the runner; clean install cannot be guaranteed: $names"
}

# Hosted runners are disposable. Remove only this exact image-owned PG17
# directory after WinGet uninstall, service removal, process exit, and port checks.
if (Test-Path -LiteralPath $runnerPostgresRoot) {
    Remove-Item -LiteralPath $runnerPostgresRoot -Recurse -Force
}
if (Test-Path -LiteralPath $runnerPostgresRoot) {
    throw "The image PostgreSQL directory remains after cleanup: $runnerPostgresRoot"
}

# EDB can leave an ARP registration behind after its uninstaller has completed.
# Remove only an exact PostgreSQL 17 entry whose install and uninstall paths point
# into this disposable runner's image-owned PostgreSQL 17 directory.
$uninstallRegistryRoots = @(
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
    'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'
)
foreach ($registryRoot in $uninstallRegistryRoots) {
    if (!(Test-Path -LiteralPath $registryRoot)) { continue }
    foreach ($registryKey in Get-ChildItem -LiteralPath $registryRoot -ErrorAction SilentlyContinue) {
        $entry = Get-ItemProperty -LiteralPath $registryKey.PSPath -ErrorAction SilentlyContinue
        if (!$entry -or [string]$entry.DisplayName -notmatch '(?i)^PostgreSQL 17(?:\s|$)') { continue }
        if ([string]$entry.DisplayVersion -notmatch '^17\.') { continue }
        if ([string]::IsNullOrWhiteSpace([string]$entry.InstallLocation) -or
            [string]::IsNullOrWhiteSpace([string]$entry.UninstallString)) { continue }

        $registeredInstallValue = [Environment]::ExpandEnvironmentVariables([string]$entry.InstallLocation)
        $registeredInstall = [System.IO.Path]::GetFullPath($registeredInstallValue).TrimEnd('\')
        if ($registeredInstall -ine $runnerPostgresRoot) { continue }
        $uninstallCommand = [Environment]::ExpandEnvironmentVariables([string]$entry.UninstallString)
        if ($uninstallCommand.IndexOf($runnerPostgresRoot, [System.StringComparison]::OrdinalIgnoreCase) -lt 0) { continue }

        Write-Host "[INFO] Removing orphaned PostgreSQL 17 ARP registration at $($registryKey.Name)"
        Remove-Item -LiteralPath $registryKey.PSPath -Recurse -Force
    }
}

$afterInventory = @(& $winget list --id PostgreSQL.PostgreSQL.17 --exact --source winget --accept-source-agreements --disable-interactivity 2>&1)
$afterInventoryText = $afterInventory -join [Environment]::NewLine
Write-Host ("[INFO] Final WinGet PostgreSQL 17 inventory:" + [Environment]::NewLine + $afterInventoryText)
if ($afterInventoryText -match '(?i)PostgreSQL\.PostgreSQL\.17') {
    throw "WinGet still reports PostgreSQL 17 as installed after cleanup: $afterInventoryText"
}

Write-Host '[PASS] Hosted runner has no preinstalled PostgreSQL 17 package, service, process, install directory, or active listener.' -ForegroundColor Green
