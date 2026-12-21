# Smoke-test the Windows NSIS installer on a clean GitHub Actions Windows runner.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallerPath,
    [ValidateRange(3, 60)]
    [int]$LaunchWaitSeconds = 8,
    [string]$UiSmokeTestDll = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Installer = (Resolve-Path -LiteralPath $InstallerPath).Path
$InstallDir = Join-Path $env:ProgramFiles 'Vet med'
$Uninstaller = Join-Path $InstallDir 'uninstall.exe'

if (Test-Path -LiteralPath $InstallDir) {
    throw "Expected a clean runner, but the install directory already exists: $InstallDir"
}

Write-Host "Installing silently: $Installer" -ForegroundColor Cyan
$previousSetupFlag = $env:VETMED_SKIP_SERVER_SETUP
$env:VETMED_SKIP_SERVER_SETUP = '1'
try {
    $InstallProcess = Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru
}
finally {
    if ($null -eq $previousSetupFlag) { Remove-Item Env:VETMED_SKIP_SERVER_SETUP -ErrorAction SilentlyContinue }
    else { $env:VETMED_SKIP_SERVER_SETUP = $previousSetupFlag }
}
if ($InstallProcess.ExitCode -ne 0) {
    throw "NSIS installer failed with exit code $($InstallProcess.ExitCode)."
}
if (!(Test-Path -LiteralPath $InstallDir -PathType Container)) {
    throw "Installer exited successfully but the expected per-machine install directory was not created: $InstallDir"
}

# A successful EXE installation is not enough: the clinic server runtime must
# be included at the exact path consumed by the NSIS post-install hook.
$ServerPackage = Join-Path $InstallDir 'resources\server-package'
$RequiredPayload = @(
    'apps\server\app\main.py',
    'apps\server\migrations\versions\0013_primary_admin_password_policy.py',
    'apps\server\migrations\versions\0014_invoice_inventory_posting.py',
    'apps\server\migrations\versions\0015_restrict_anesthesia_visit_delete.py',
    'apps\server\migrations\versions\0016_login_attempt_ip_index.py',
    'apps\server\app\schema_guard.py',
        'apps\server\requirements.txt',
    'scripts\first-run-local-server.ps1',
    'scripts\install-api-task.ps1',
    'scripts\run-api-service.ps1',
    'scripts\join-clinic.ps1'
)
foreach ($RelativePath in $RequiredPayload) {
    $PayloadFile = Join-Path $ServerPackage $RelativePath
    if (!(Test-Path -LiteralPath $PayloadFile -PathType Leaf)) {
        throw "The Windows installer is missing a required automatic server setup file: $PayloadFile"
    }
}
Write-Host '[PASS] Bundled server runtime and migrations are present in the installed resources directory.' -ForegroundColor Green
if (!(Test-Path -LiteralPath $Uninstaller -PathType Leaf)) {
    throw "Installed uninstaller is missing: $Uninstaller"
}

# A marker in ProgramData must survive uninstall: clinic database/media are stored
# outside the app installation directory and must never be removed with the UI.
$PreservationDir = Join-Path $env:ProgramData 'VetMed'
New-Item -ItemType Directory -Force -Path $PreservationDir | Out-Null
$PreservationMarker = Join-Path $PreservationDir 'installer-smoke-preservation.txt'
Set-Content -LiteralPath $PreservationMarker -Value 'preserve' -Encoding ASCII

$Application = Get-ChildItem -LiteralPath $InstallDir -Filter '*.exe' -File |
    Where-Object { $_.Name -ine 'uninstall.exe' } |
    Select-Object -First 1
if (!$Application) {
    throw "No application executable was found in $InstallDir."
}

# Verify Windows enforces the same least-privilege ACL design used by the
# production API task: read runtime files, write clinic data, deny the CA key.
$AclSmokeRoot = Join-Path $env:ProgramData ("VetMed-LocalService-Smoke-" + [guid]::NewGuid().ToString('N'))
$AclAppsRoot = Join-Path $AclSmokeRoot 'apps'
$AclServerRoot = Join-Path $AclAppsRoot 'server'
$AclScriptsRoot = Join-Path $AclSmokeRoot 'scripts'
$AclDataRoot = Join-Path $AclSmokeRoot 'data'
$AclRuntimeFile = Join-Path $AclServerRoot 'runtime.txt'
$AclCaPrivateKey = Join-Path $AclServerRoot 'vetmed-root-ca.key.pem'
$AclDataFile = Join-Path $AclDataRoot 'localservice-write.txt'
$AclReportFile = Join-Path $AclDataRoot 'localservice-acl-result.json'
$AclProbeScript = Join-Path $AclScriptsRoot 'probe.ps1'
$AclTaskName = 'VetMed-LocalService-Smoke-' + [guid]::NewGuid().ToString('N')
$ServiceSid = '*S-1-5-19'

function Invoke-AclSmokeIcacls([string[]]$Arguments) {
    & icacls.exe @Arguments | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "icacls failed while preparing LocalService acceptance test: $($Arguments -join ' ')"
    }
}

try {
    New-Item -ItemType Directory -Force -Path $AclSmokeRoot | Out-Null
    Invoke-AclSmokeIcacls @(
        $AclSmokeRoot, '/inheritance:r', '/grant:r',
        '*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F'
    )
    New-Item -ItemType Directory -Force -Path $AclAppsRoot, $AclScriptsRoot, $AclDataRoot, $AclServerRoot | Out-Null
    Set-Content -LiteralPath $AclRuntimeFile -Value 'runtime-readable' -Encoding ASCII
    Set-Content -LiteralPath $AclCaPrivateKey -Value 'ca-private-key-must-not-be-readable' -Encoding ASCII

    Invoke-AclSmokeIcacls @($AclSmokeRoot, '/grant', "${ServiceSid}:(RX)")
    Invoke-AclSmokeIcacls @($AclAppsRoot, '/grant', "${ServiceSid}:(RX)")
    Invoke-AclSmokeIcacls @($AclServerRoot, '/grant', "${ServiceSid}:(OI)(CI)RX", '/T', '/C')
    Invoke-AclSmokeIcacls @($AclScriptsRoot, '/grant', "${ServiceSid}:(OI)(CI)RX", '/T', '/C')
    Invoke-AclSmokeIcacls @($AclDataRoot, '/grant', "${ServiceSid}:(OI)(CI)M", '/T', '/C')
    Invoke-AclSmokeIcacls @($AclCaPrivateKey, '/deny', "${ServiceSid}:R")

    $probeTemplate = @'
$ErrorActionPreference = 'Stop'
$runtimeReadable = $false
$dataWritable = $false
$caKeyReadable = $false
try { $null = Get-Content -LiteralPath '__RUNTIME_FILE__' -Raw -ErrorAction Stop; $runtimeReadable = $true } catch { }
try { Set-Content -LiteralPath '__DATA_FILE__' -Value 'localservice-write-ok' -Encoding ASCII -ErrorAction Stop; $dataWritable = $true } catch { }
try { $null = Get-Content -LiteralPath '__CA_PRIVATE_KEY__' -Raw -ErrorAction Stop; $caKeyReadable = $true } catch { }
$result = [ordered]@{
    runtime_read = $runtimeReadable
    data_write = $dataWritable
    ca_key_read = $caKeyReadable
}
$result | ConvertTo-Json -Compress | Set-Content -LiteralPath '__REPORT_FILE__' -Encoding ASCII
'@
    $probe = $probeTemplate.Replace('__RUNTIME_FILE__', $AclRuntimeFile).
        Replace('__DATA_FILE__', $AclDataFile).
        Replace('__CA_PRIVATE_KEY__', $AclCaPrivateKey).
        Replace('__REPORT_FILE__', $AclReportFile)
    Set-Content -LiteralPath $AclProbeScript -Value $probe -Encoding UTF8

    $PowerShellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $ProbeArguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $AclProbeScript + '"'
    $AclAction = New-ScheduledTaskAction -Execute $PowerShellExe -Argument $ProbeArguments
    $AclPrincipal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\LOCAL SERVICE' -LogonType ServiceAccount -RunLevel Limited
    $AclSettings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 30) -StartWhenAvailable
    Register-ScheduledTask -TaskName $AclTaskName -Action $AclAction -Principal $AclPrincipal -Settings $AclSettings -Description 'Temporary Vet med LocalService ACL smoke test.' -Force | Out-Null
    Start-ScheduledTask -TaskName $AclTaskName

    $AclDeadline = [DateTime]::UtcNow.AddSeconds(25)
    while (!(Test-Path -LiteralPath $AclReportFile -PathType Leaf) -and [DateTime]::UtcNow -lt $AclDeadline) {
        Start-Sleep -Milliseconds 500
    }
    if (!(Test-Path -LiteralPath $AclReportFile -PathType Leaf)) {
        $TaskInfo = Get-ScheduledTaskInfo -TaskName $AclTaskName -ErrorAction SilentlyContinue
        $TaskResult = if ($TaskInfo) { $TaskInfo.LastTaskResult } else { 'unknown' }
        throw "LocalService ACL smoke task produced no result file (last task result: $TaskResult)."
    }

    $AclResult = Get-Content -LiteralPath $AclReportFile -Raw | ConvertFrom-Json
    if (!$AclResult.runtime_read -or !$AclResult.data_write -or $AclResult.ca_key_read) {
        throw "LocalService ACL expectations failed: runtime_read=$($AclResult.runtime_read), data_write=$($AclResult.data_write), ca_key_read=$($AclResult.ca_key_read)."
    }
    Write-Host '[PASS] LocalService can read runtime files and write clinic data, but cannot read the CA signing key.' -ForegroundColor Green
}
finally {
    Stop-ScheduledTask -TaskName $AclTaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $AclTaskName -Confirm:$false -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $AclSmokeRoot -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "Installed application executable: $($Application.FullName)" -ForegroundColor Cyan

if (-not [string]::IsNullOrWhiteSpace($UiSmokeTestDll)) {
    $UiSmokeTestDll = (Resolve-Path -LiteralPath $UiSmokeTestDll).Path
    Write-Host 'Running FlaUI UI Automation smoke test against the installed application...' -ForegroundColor Cyan
    # WebView2 enables renderer accessibility on demand in normal desktop use.
    # Force the accessibility tree only for this automated test process; do not
    # persist this diagnostic browser flag in the installed app or release.
    $PreviousWebView2Arguments = $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS
    $WebView2Arguments = @()
    if (-not [string]::IsNullOrWhiteSpace($PreviousWebView2Arguments)) {
        $WebView2Arguments += @(
            $PreviousWebView2Arguments -split '\s+' |
                Where-Object { $_ -and $_ -ne '--disable-renderer-accessibility' }
        )
    }
    $WebView2Arguments += '--force-renderer-accessibility'
    $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = $WebView2Arguments -join ' '
    try {
        & dotnet $UiSmokeTestDll $Application.FullName
        $UiSmokeExitCode = $LASTEXITCODE
    }
    finally {
        if ($null -eq $PreviousWebView2Arguments) {
            Remove-Item Env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS -ErrorAction SilentlyContinue
        }
        else {
            $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = $PreviousWebView2Arguments
        }
    }
    if ($UiSmokeExitCode -ne 0) {
        throw "FlaUI UI Automation smoke test failed with exit code $UiSmokeExitCode."
    }
    Write-Host '[PASS] FlaUI verified the installed Vet med login window and accessible controls.' -ForegroundColor Green
}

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
if (!(Test-Path -LiteralPath $PreservationMarker -PathType Leaf)) {
    throw 'The uninstaller removed the ProgramData preservation marker. Clinic data must survive app removal.'
}
Remove-Item -LiteralPath $PreservationMarker -Force
$VetMedProgramData = Join-Path $env:ProgramData 'VetMed'
if (Test-Path -LiteralPath $VetMedProgramData -PathType Container) {
    $RemainingProgramData = @(Get-ChildItem -LiteralPath $VetMedProgramData -Force -ErrorAction SilentlyContinue)
    if ($RemainingProgramData.Count -eq 0) {
        Remove-Item -LiteralPath $VetMedProgramData -Force
    }
}
Write-Host '[PASS] NSIS install, bundled server payload, launch, uninstall and data-preservation smoke tests completed.' -ForegroundColor Green
