# Smoke-test the Windows NSIS installer on a clean GitHub Actions Windows runner.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallerPath,
    [ValidateRange(3, 60)]
    [int]$LaunchWaitSeconds = 8
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Installer = (Resolve-Path -LiteralPath $InstallerPath).Path
$InstallDir = Join-Path $env:LOCALAPPDATA 'Vet med'
$Uninstaller = Join-Path $InstallDir 'uninstall.exe'

if (Test-Path -LiteralPath $InstallDir) {
    throw "Expected a clean runner, but the install directory already exists: $InstallDir"
}

Write-Host "Installing silently: $Installer" -ForegroundColor Cyan
$InstallProcess = Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru
if ($InstallProcess.ExitCode -ne 0) {
    throw "NSIS installer failed with exit code $($InstallProcess.ExitCode)."
}
if (!(Test-Path -LiteralPath $InstallDir -PathType Container)) {
    throw "Installer exited successfully but the expected per-user install directory was not created: $InstallDir"
}
if (!(Test-Path -LiteralPath $Uninstaller -PathType Leaf)) {
    throw "Installed uninstaller is missing: $Uninstaller"
}

$Application = Get-ChildItem -LiteralPath $InstallDir -Filter '*.exe' -File |
    Where-Object { $_.Name -ine 'uninstall.exe' } |
    Select-Object -First 1
if (!$Application) {
    throw "No application executable was found in $InstallDir."
}
Write-Host "Installed application executable: $($Application.FullName)" -ForegroundColor Cyan

$AppProcess = Start-Process -FilePath $Application.FullName -PassThru
try {
    Start-Sleep -Seconds $LaunchWaitSeconds
    $AppProcess.Refresh()
    if ($AppProcess.HasExited) {
        throw "The installed desktop process exited during the $LaunchWaitSeconds-second launch smoke test (exit code $($AppProcess.ExitCode))."
    }
    Write-Host '[PASS] Installed desktop process remained running after launch.' -ForegroundColor Green
}
finally {
    $AppProcess.Refresh()
    if (!$AppProcess.HasExited) {
        Stop-Process -Id $AppProcess.Id -Force -ErrorAction SilentlyContinue
    }
}

Write-Host 'Uninstalling silently...' -ForegroundColor Cyan
$UninstallProcess = Start-Process -FilePath $Uninstaller -ArgumentList '/S' -Wait -PassThru
if ($UninstallProcess.ExitCode -ne 0) {
    throw "NSIS uninstaller failed with exit code $($UninstallProcess.ExitCode)."
}

$Deadline = [DateTime]::UtcNow.AddSeconds(30)
while ((Test-Path -LiteralPath $InstallDir) -and [DateTime]::UtcNow -lt $Deadline) {
    Start-Sleep -Seconds 1
}
if (Test-Path -LiteralPath $InstallDir) {
    throw "Uninstaller returned successfully but the install directory remains: $InstallDir"
}
Write-Host '[PASS] NSIS install, application launch and uninstall smoke test completed.' -ForegroundColor Green
