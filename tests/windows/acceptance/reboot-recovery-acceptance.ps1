#requires -RunAsAdministrator
# Run only on a disposable Windows test machine: -ArmAndRestart intentionally reboots it.
[CmdletBinding()]
param(
    [switch]$ArmAndRestart,
    [switch]$AfterReboot,
    [ValidateRange(60, 600)]
    [int]$TimeoutSeconds = 300
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$TaskName = 'VetMed-Reboot-Recovery-Acceptance'
$StateRoot = Join-Path $env:ProgramData 'VetMed\Acceptance\RebootRecovery'
$StateFile = Join-Path $StateRoot 'state.json'
$ReportFile = Join-Path $StateRoot 'report.json'

function Write-RebootReport {
    param(
        [Parameter(Mandatory = $true)][string]$Status,
        [Parameter(Mandatory = $true)][string]$Message,
        [hashtable]$Checks = @{}
    )
    $report = [ordered]@{
        status = $Status
        message = $Message
        machine = $env:COMPUTERNAME
        completed_at_utc = [DateTime]::UtcNow.ToString('o')
        checks = $Checks
    }
    New-Item -ItemType Directory -Path $StateRoot -Force | Out-Null
    [IO.File]::WriteAllText(
        $ReportFile,
        ($report | ConvertTo-Json -Depth 6),
        (New-Object System.Text.UTF8Encoding($false))
    )
}

if ($ArmAndRestart -eq $AfterReboot) {
    throw 'Specify exactly one mode: -ArmAndRestart or -AfterReboot.'
}
if ($env:OS -ne 'Windows_NT') {
    throw 'The reboot acceptance test requires Windows.'
}

if ($ArmAndRestart) {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    try {
        $principal = New-Object System.Security.Principal.WindowsPrincipal($identity)
        if (!$principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
            throw 'Run the reboot acceptance test from an elevated PowerShell window.'
        }
    }
    finally {
        $identity.Dispose()
    }

    $postgres = Get-Service -Name 'VetMedPostgreSQL17' -ErrorAction Stop
    $apiTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction Stop
    if ($postgres.Status -ne 'Running') {
        throw 'VetMedPostgreSQL17 must be running before the reboot test is armed.'
    }
    if ($apiTask.State -eq 'Disabled') {
        throw 'The VetMed API startup task is disabled; refusing to reboot.'
    }

    $joinPackage = Join-Path $env:PUBLIC 'Documents\Vet med\VetMed-Clinic-Join.zip'
    if (!(Test-Path -LiteralPath $joinPackage -PathType Leaf)) {
        throw "The server join package is missing: $joinPackage"
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::OpenRead($joinPackage)
    try {
        $entry = $zip.GetEntry('clinic.json')
        if (!$entry) { throw 'The clinic join package has no clinic.json entry.' }
        $reader = New-Object System.IO.StreamReader($entry.Open())
        try { $clinic = ConvertFrom-Json -InputObject $reader.ReadToEnd() }
        finally { $reader.Dispose() }
    }
    finally { $zip.Dispose() }

    $serverIp = $null
    if (![Net.IPAddress]::TryParse([string]$clinic.server_ip, [ref]$serverIp) -or
        $serverIp.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) {
        throw 'The clinic join package contains an invalid server IPv4 address.'
    }
    if ($clinic.hostname -cne 'vetmed.local' -or [int]$clinic.api_port -ne 8765) {
        throw 'The clinic join package does not match the supported local server endpoint.'
    }
    $localAddresses = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
        Where-Object { $_.IPAddress -notlike '127.*' } |
        ForEach-Object { $_.IPAddress })
    if ($localAddresses -notcontains $serverIp.ToString()) {
        throw "The join package server IP $serverIp is not assigned to this machine; refusing to run the reboot test."
    }
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    foreach ($prebootUrl in @(
        "https://$($clinic.hostname):$([int]$clinic.api_port)/health/ready",
        "https://$($serverIp.ToString()):$([int]$clinic.api_port)/health/ready"
    )) {
        $prebootHealth = Invoke-RestMethod -Uri $prebootUrl -TimeoutSec 10
        if ($prebootHealth.status -ne 'ready' -or $prebootHealth.database -ne 'reachable' -or $prebootHealth.storage -ne 'writable') {
            throw "Pre-reboot baseline is not healthy at $prebootUrl; refusing to reboot."
        }
    }

    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        throw "A task named $TaskName already exists. Inspect and remove the previous acceptance task before retrying."
    }

    New-Item -ItemType Directory -Path $StateRoot -Force | Out-Null
    $scriptCopy = Join-Path $StateRoot 'reboot-recovery-acceptance.ps1'
    Copy-Item -LiteralPath $PSCommandPath -Destination $scriptCopy -Force
    $state = [ordered]@{
        armed_at_utc = [DateTime]::UtcNow.ToString('o')
        machine = $env:COMPUTERNAME
        hostname = [string]$clinic.hostname
        server_ip = $serverIp.ToString()
        api_port = [int]$clinic.api_port
        postgres_service = 'VetMedPostgreSQL17'
        api_task = 'VetMed API'
        timeout_seconds = $TimeoutSeconds
    }
    [IO.File]::WriteAllText($StateFile, ($state | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
    if (Test-Path -LiteralPath $ReportFile) {
        Remove-Item -LiteralPath $ReportFile -Force
    }

    $powerShellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $scriptCopy + '" -AfterReboot -TimeoutSeconds ' + $TimeoutSeconds
    $action = New-ScheduledTaskAction -Execute $powerShellExe -Argument $arguments -WorkingDirectory $StateRoot
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $system = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $system -Settings $settings -Description 'One-time Vet med full Windows reboot recovery acceptance test.' | Out-Null

    Write-Host '[ARMED] A one-time startup task will verify PostgreSQL and the HTTPS API after Windows boots.' -ForegroundColor Yellow
    Write-Host "The machine is about to reboot. Report path after startup: $ReportFile" -ForegroundColor Yellow
    Restart-Computer -Force
    return
}

if (!(Test-Path -LiteralPath $StateFile -PathType Leaf)) {
    throw "Reboot acceptance state is missing: $StateFile"
}
$state = Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json
if ($state.machine -cne $env:COMPUTERNAME) {
    throw 'The reboot acceptance state belongs to a different Windows machine.'
}

$checks = @{}
try {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
    $lastBootUtc = $os.LastBootUpTime.ToUniversalTime()
    $armedUtc = [DateTime]::Parse([string]$state.armed_at_utc).ToUniversalTime()
    if ($lastBootUtc -le $armedUtc) {
        throw "Windows did not complete a full reboot after the test was armed. LastBootUpTime=$($lastBootUtc.ToString('o')); ArmedAt=$($armedUtc.ToString('o'))."
    }
    $checks.full_windows_reboot = $true
    $checks.last_boot_utc = $lastBootUtc.ToString('o')

    $deadline = [DateTime]::UtcNow.AddSeconds([int]$state.timeout_seconds)
    $ready = $false
    $lastError = 'Services have not reported ready.'
    while ([DateTime]::UtcNow -lt $deadline) {
        try {
            $postgres = Get-Service -Name ([string]$state.postgres_service) -ErrorAction Stop
            $apiTask = Get-ScheduledTask -TaskName ([string]$state.api_task) -ErrorAction Stop
            if ($postgres.Status -ne 'Running') {
                throw "PostgreSQL service state is $($postgres.Status)."
            }
            if ($apiTask.State -eq 'Disabled') {
                throw 'The VetMed API startup task is disabled.'
            }

            $dnsUrl = "https://$($state.hostname):$([int]$state.api_port)/health/ready"
            $ipUrl = "https://$($state.server_ip):$([int]$state.api_port)/health/ready"
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $dnsHealth = Invoke-RestMethod -Uri $dnsUrl -TimeoutSec 8
            $ipHealth = Invoke-RestMethod -Uri $ipUrl -TimeoutSec 8
            foreach ($health in @($dnsHealth, $ipHealth)) {
                if ($health.status -ne 'ready' -or $health.database -ne 'reachable' -or $health.storage -ne 'writable') {
                    throw 'The API returned an unexpected readiness response after Windows reboot.'
                }
            }
            $ready = $true
            break
        }
        catch {
            $lastError = $_.Exception.Message
            Start-Sleep -Seconds 5
        }
    }
    if (!$ready) {
        throw "Post-reboot service/API readiness timed out: $lastError"
    }

    $checks.postgres_service_running = $true
    $checks.api_startup_task_present = $true
    $checks.https_dns_endpoint_ready = $true
    $checks.https_lan_ip_endpoint_ready = $true
    Write-RebootReport -Status 'PASS' -Message 'A complete Windows reboot preserved the clinic services and restored trusted HTTPS/database readiness.' -Checks $checks
    Write-Host "[PASS] Full Windows reboot recovery completed. Report: $ReportFile" -ForegroundColor Green
}
catch {
    Write-RebootReport -Status 'FAIL' -Message $_.Exception.ToString() -Checks $checks
    Write-Error "Post-reboot recovery acceptance failed. Report: $ReportFile. $($_.Exception.Message)"
    exit 1
}
finally {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
}
