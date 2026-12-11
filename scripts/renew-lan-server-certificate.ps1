#requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$ServerIp
)
$DnsName = 'vetmed.local'

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$parsedAddress = $null
if (![System.Net.IPAddress]::TryParse($ServerIp, [ref]$parsedAddress) -or $parsedAddress.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
    throw 'ServerIp must be a valid IPv4 address.'
}

$InstallRoot = Join-Path $env:ProgramData 'VetMed'
$ServerRoot = Join-Path $InstallRoot 'apps\server'
$CertDirectory = Join-Path $ServerRoot 'certs'
$Python = Join-Path $ServerRoot '.venv\Scripts\python.exe'
$RootCertificate = Join-Path $CertDirectory 'vetmed-root-ca.crt.pem'
$RootPrivateKey = Join-Path $CertDirectory 'vetmed-root-ca.key.pem'
$ServerCertificate = Join-Path $CertDirectory 'vetmed-server.crt.pem'
$ServerPrivateKey = Join-Path $CertDirectory 'vetmed-server.key.pem'
$TaskName = 'VetMed API'

foreach ($path in @($Python, $RootCertificate, $RootPrivateKey, $ServerCertificate, $ServerPrivateKey)) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Required Vet med TLS renewal file is missing: $path"
    }
}

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (!$task) { throw 'Vet med API scheduled task is missing. Complete first-run server setup before renewing TLS.' }
$ApiWasRunning = $task.State -in @('Running', 'Queued')
$backupRoot = Join-Path (Join-Path $InstallRoot 'data\cert-renewals') ([guid]::NewGuid().ToString('N'))
$certificatePairChanged = $false
$rollbackSucceeded = $false
$setupIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
try { $setupSid = $setupIdentity.User.Value } finally { $setupIdentity.Dispose() }

function Stop-VetMedApiAndVerifyListener {
    if ($ApiWasRunning) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        $deadline = [DateTime]::UtcNow.AddSeconds(30)
        $stopped = $false
        do {
            $current = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
            if (!$current -or $current.State -notin @('Running', 'Queued')) { $stopped = $true; break }
            Start-Sleep -Seconds 1
        } while ([DateTime]::UtcNow -lt $deadline)
        if (!$stopped) { throw 'Vet med API task did not stop within 30 seconds.' }
    }
    $listeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
    if ($listeners.Count -gt 0) {
        $owners = ($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
        throw "A process still listens on TCP/8765 (PID: $owners). TLS files were not replaced."
    }
}

function Set-VetMedTlsRuntimeAcl {
    & icacls.exe $CertDirectory /grant '*S-1-5-19:(RX)' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not grant LocalService directory access to the TLS certificate folder.' }
    # Runtime preflight verifies the renewed server leaf against the public
    # clinic CA certificate. The service needs read access to that CA file too.
    foreach ($file in @($ServerCertificate, $ServerPrivateKey, $RootCertificate)) {
        & icacls.exe $file /grant '*S-1-5-19:R' | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not grant LocalService read access to renewed TLS file: $file" }
    }
    if (Test-Path -LiteralPath $RootPrivateKey -PathType Leaf) {
        & icacls.exe $RootPrivateKey /deny '*S-1-5-19:R' | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Could not preserve LocalService denial on the clinic CA signing key.' }
    }
}

function Wait-VetMedApiReady([int]$TimeoutSeconds = 120) {
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    $lastError = 'No response'
    while ([DateTime]::UtcNow -lt $deadline) {
        try {
            $health = Invoke-RestMethod -Uri ('https://{0}:8765/health/ready' -f $DnsName) -TimeoutSec 5 -UseBasicParsing
            if ($health.status -eq 'ready' -and $health.database -eq 'reachable' -and $health.storage -eq 'writable') { return $true }
            $lastError = 'The API returned an unexpected readiness response.'
        } catch { $lastError = $_.Exception.Message }
        Start-Sleep -Seconds 2
    }
    throw "Vet med API did not become healthy within $TimeoutSeconds seconds. Last error: $lastError"
}

try {
    New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null
    & icacls.exe $backupRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "*${setupSid}:(OI)(CI)F" /T /C | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not protect the temporary TLS rollback directory.' }
    Copy-Item -LiteralPath $ServerCertificate -Destination (Join-Path $backupRoot 'vetmed-server.crt.pem') -Force
    Copy-Item -LiteralPath $ServerPrivateKey -Destination (Join-Path $backupRoot 'vetmed-server.key.pem') -Force

    Stop-VetMedApiAndVerifyListener
    # Mark the pair as potentially changed before invoking Python. Even an
    # unexpected interpreter/process failure must trigger restoration of the
    # protected old pair, not leave a half-written cert/key combination.
    $certificatePairChanged = $true
    Push-Location $ServerRoot
    try {
        & $Python -m app.tls --renew-server --output $CertDirectory --dns-name $DnsName --server-ip $ServerIp
        if ($LASTEXITCODE -ne 0) { throw 'The clinic HTTPS leaf certificate renewal command failed.' }
    } finally { Pop-Location }
    Set-VetMedTlsRuntimeAcl

    if ($ApiWasRunning) {
        Start-ScheduledTask -TaskName $TaskName
        $null = Wait-VetMedApiReady -TimeoutSeconds 120
    }
    Remove-Item -LiteralPath $backupRoot -Recurse -Force -ErrorAction SilentlyContinue
    $rollbackSucceeded = $true
} catch {
    $failure = $_
    if ($certificatePairChanged -and (Test-Path -LiteralPath (Join-Path $backupRoot 'vetmed-server.crt.pem')) -and (Test-Path -LiteralPath (Join-Path $backupRoot 'vetmed-server.key.pem'))) {
        try {
            Stop-VetMedApiAndVerifyListener
            Copy-Item -LiteralPath (Join-Path $backupRoot 'vetmed-server.crt.pem') -Destination $ServerCertificate -Force
            Copy-Item -LiteralPath (Join-Path $backupRoot 'vetmed-server.key.pem') -Destination $ServerPrivateKey -Force
            Set-VetMedTlsRuntimeAcl
            $rollbackSucceeded = $true
            if ($ApiWasRunning) {
                Start-ScheduledTask -TaskName $TaskName
                $null = Wait-VetMedApiReady -TimeoutSeconds 120
            }
            Write-Warning 'The previous HTTPS certificate/key pair was restored successfully.'
        } catch {
            $rollbackSucceeded = $false
            Write-Warning "TLS rollback failed. Keep the API stopped and preserve the backup directory '$backupRoot'. Error: $($_.Exception.Message)"
        }
    } else {
        $rollbackSucceeded = $true
    }
    if ($rollbackSucceeded) {
        Remove-Item -LiteralPath $backupRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
    throw $failure
}

Write-Host ''
Write-Host '[READY] Vet med HTTPS server certificate renewed; the clinic root CA was preserved.' -ForegroundColor Green
Write-Host "DNS name: $DnsName"
Write-Host "Server IPv4: $ServerIp"
if ($ApiWasRunning) {
    Write-Host 'The API restarted and passed its HTTPS readiness check.' -ForegroundColor Green
} else {
    Write-Warning 'The API was already stopped and remains stopped. Start the VetMed API task after reviewing the renewed certificate.'
}
Write-Host 'Existing clients do not need to reinstall CA trust. If the server IP changed, regenerate the clinic join ZIP and re-run join-clinic.ps1 on each employee PC to update its hosts entry.'
