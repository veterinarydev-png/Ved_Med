#requires -RunAsAdministrator
[CmdletBinding()]
param(
    [string]$PackagePath = '',
    [switch]$Interactive
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:OS -ne 'Windows_NT') { throw 'Vet med clinic joining is supported on Windows 10/11 only.' }
if (!$PackagePath -and $Interactive) {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    $dialog.Title = 'Select the Vet med clinic join package'
    $dialog.Filter = 'Vet med clinic join package (*.zip)|*.zip'
    $dialog.Multiselect = $false
    $dialog.CheckFileExists = $true
    $dialog.InitialDirectory = [Environment]::GetFolderPath('Desktop')
    if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) {
        Write-Host 'Clinic join was skipped. You can configure the server later from Vet med login settings.' -ForegroundColor Yellow
        exit 10
    }
    $PackagePath = $dialog.FileName
}
if (!$PackagePath -or !(Test-Path -LiteralPath $PackagePath -PathType Leaf)) {
    throw 'Select a valid Vet med clinic join package.'
}
$PackagePath = (Resolve-Path -LiteralPath $PackagePath).Path
$Work = Join-Path $env:TEMP ("VetMed-Clinic-Join-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $Work | Out-Null
try {
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [System.IO.Compression.ZipFile]::OpenRead($PackagePath)
    try {
        if ($archive.Entries.Count -ne 2) {
            throw 'The clinic join package must contain exactly two public files.'
        }
        $totalExpandedBytes = 0L
        $allowedEntries = @('clinic.json', 'vetmed-root-ca.cer')
        foreach ($entry in $archive.Entries) {
            $normalized = $entry.FullName.Replace('\', '/')
            if ([IO.Path]::IsPathRooted($entry.FullName) -or $normalized -match '(^|/)\.\.(/|$)') {
                throw 'The join package contains an unsafe file path and was rejected.'
            }
            if ($entry.FullName -notin $allowedEntries -or $entry.FullName.Contains('/')) {
                throw 'The join package contains an unexpected file and was rejected.'
            }
            $totalExpandedBytes += [long]$entry.Length
        }
        if ($totalExpandedBytes -gt 1MB) {
            throw 'The clinic join package is larger than the allowed 1 MiB limit.'
        }
    } finally { $archive.Dispose() }

    [System.IO.Compression.ZipFile]::ExtractToDirectory($PackagePath, $Work)
    $InfoFile = Join-Path $Work 'clinic.json'
    $CaFile = Join-Path $Work 'vetmed-root-ca.cer'
    if (!(Test-Path $InfoFile -PathType Leaf) -or !(Test-Path $CaFile -PathType Leaf)) {
        throw 'The clinic join package is incomplete.'
    }

    $Clinic = Get-Content -LiteralPath $InfoFile -Raw | ConvertFrom-Json
    if ($Clinic.version -ne 1) { throw 'This clinic join package version is not supported.' }
    $Hostname = [string]$Clinic.hostname
    if ($Hostname -cne 'vetmed.local') { throw 'This join package does not identify the supported Vet med clinic hostname.' }
    $ServerIp = $null
    if (![System.Net.IPAddress]::TryParse([string]$Clinic.server_ip, [ref]$ServerIp) -or
        $ServerIp.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
        throw 'The clinic server IPv4 address in this package is invalid.'
    }
    $Port = [int]$Clinic.api_port
    if ($Port -lt 1 -or $Port -gt 65535) { throw 'The clinic API port is invalid.' }

    $CaHash = (Get-FileHash -LiteralPath $CaFile -Algorithm SHA256).Hash.ToUpperInvariant()
    $Pin = $CaHash.Substring($CaHash.Length - 16)
    Write-Host ''
    Write-Host 'Vet med clinic security verification' -ForegroundColor Cyan
    Write-Host "Clinic host: $Hostname ($ServerIp)"
    Write-Host "CA certificate SHA-256: $CaHash"
    Write-Host "Verification code: $Pin" -ForegroundColor Yellow
    Write-Host 'Compare the 16-character code with the code shown on the main clinic PC before continuing.'
    $Confirmation = (Read-Host 'Enter the 16-character code').Trim().ToUpperInvariant()
    if ($Confirmation -cne $Pin) {
        throw 'The clinic certificate verification code did not match. No certificate or network settings were changed.'
    }

    Write-Host '[Vet med] Trusting the verified clinic CA for this Windows user...' -ForegroundColor Cyan
    $caCertificate = $null
    try {
        $caCertificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($CaFile)
        $basicConstraints = $caCertificate.Extensions |
            Where-Object { $_.Oid.Value -eq '2.5.29.19' } |
            Select-Object -First 1
        if (!$basicConstraints -or
            -not ([System.Security.Cryptography.X509Certificates.X509BasicConstraintsExtension]$basicConstraints).CertificateAuthority) {
            throw 'The verified clinic certificate is not marked as a CA certificate.'
        }

    
    function Invoke-CertUtil([string]$Arguments) {
        $startInfo = New-Object System.Diagnostics.ProcessStartInfo
        $startInfo.FileName = Join-Path $env:SystemRoot 'System32\certutil.exe'
        $startInfo.Arguments = $Arguments
        $startInfo.UseShellExecute = $false
        $startInfo.RedirectStandardOutput = $true
        $startInfo.RedirectStandardError = $true
        $startInfo.CreateNoWindow = $true
        $process = New-Object System.Diagnostics.Process
        $process.StartInfo = $startInfo
        try {
            if (!$process.Start()) { throw 'Could not start Windows certutil.exe.' }
            $stdout = $process.StandardOutput.ReadToEnd()
            $stderr = $process.StandardError.ReadToEnd()
            $process.WaitForExit()
            return [pscustomobject]@{
                ExitCode = $process.ExitCode
                Output = ($stdout + [Environment]::NewLine + $stderr).Trim()
            }
        }
        finally {
            $process.Dispose()
        }
    }
    
    function Install-VerifiedCurrentUserRootCertificate([string]$CertificatePath, [string]$ExpectedThumbprint) {
        $certutilPath = Join-Path $env:SystemRoot 'System32\certutil.exe'
        if (!(Test-Path -LiteralPath $certutilPath -PathType Leaf)) {
            throw 'Windows certutil.exe was not found.'
        }
        $normalizedThumbprint = ($ExpectedThumbprint -replace '\s', '').ToUpperInvariant()
        $queryArguments = '-user -store Root ' + $normalizedThumbprint
        $existing = Invoke-CertUtil -Arguments $queryArguments
        $existingNormalized = ($existing.Output -replace '\s', '').ToUpperInvariant()
        $alreadyTrusted = $existing.ExitCode -eq 0 -and $existingNormalized.Contains($normalizedThumbprint)
    
        if (!$alreadyTrusted) {
            $quotedCertificatePath = '"' + $CertificatePath.Replace('"', '\"') + '"'
            $importArguments = '-user -f -addstore Root ' + $quotedCertificatePath
            $import = Invoke-CertUtil -Arguments $importArguments
            if ($import.ExitCode -ne 0) {
                throw "certutil could not add the verified clinic CA to CurrentUser\Root (exit $($import.ExitCode)): $($import.Output)"
            }
        }
    
        $verified = Invoke-CertUtil -Arguments $queryArguments
        $verifiedNormalized = ($verified.Output -replace '\s', '').ToUpperInvariant()
        if ($verified.ExitCode -ne 0 -or !$verifiedNormalized.Contains($normalizedThumbprint)) {
            throw "Windows did not confirm the clinic CA thumbprint in CurrentUser\Root (exit $($verified.ExitCode)): $($verified.Output)"
        }
    
        if ($alreadyTrusted) {
            Write-Host "[Vet med] Clinic CA was already trusted in CurrentUser\Root (thumbprint $normalizedThumbprint)." -ForegroundColor Green
        } else {
            Write-Host "[Vet med] Clinic CA imported and verified in CurrentUser\Root with certutil (thumbprint $normalizedThumbprint)." -ForegroundColor Green
        }
    }

        Install-VerifiedCurrentUserRootCertificate -CertificatePath $CaFile -ExpectedThumbprint $caCertificate.Thumbprint
        Write-Host "[PASS] Clinic CA is trusted for the current Windows user (thumbprint $($caCertificate.Thumbprint))." -ForegroundColor Green
    }
    catch {
        $trustError = $_.Exception.GetBaseException().Message
        throw "Windows could not trust the verified clinic root certificate in CurrentUser\Root: $trustError"
    }
    finally {
        if ($caCertificate) { $caCertificate.Dispose() }
    }

    $HostsFile = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
    $HostsText = if (Test-Path $HostsFile) { Get-Content -LiteralPath $HostsFile -Raw } else { '' }
    $Pattern = '(?im)^\s*\d{1,3}(?:\.\d{1,3}){3}\s+' + [regex]::Escape($Hostname) + '(?:\s+.*)?$'
    $HostsText = [regex]::Replace($HostsText, $Pattern, '').TrimEnd()
    $Entry = [string]$ServerIp + [char]9 + $Hostname + ' # Vet med clinic host'
    $HostsText = $HostsText + [Environment]::NewLine + $Entry + [Environment]::NewLine
    [IO.File]::WriteAllText($HostsFile, $HostsText, (New-Object System.Text.UTF8Encoding($false)))
    ipconfig.exe /flushdns *> $null

    $ApiUrl = 'https://{0}:{1}/health/ready' -f $Hostname, $Port
    Write-Host "[Vet med] Checking the clinic API at $ApiUrl ..." -ForegroundColor Cyan
    $apiReady = $false
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $Health = Invoke-RestMethod -Uri $ApiUrl -Method Get -TimeoutSec 12
        if ($Health.status -eq 'ready') {
            $apiReady = $true
            Write-Host '[PASS] The clinic API is reachable and ready.' -ForegroundColor Green
        } else {
            Write-Warning 'The clinic host responded, but the API is not marked ready yet. The connection settings were saved.'
        }
    } catch {
        Write-Warning "The trusted connection is configured, but the clinic API could not be reached yet: $($_.Exception.Message)"
        Write-Warning 'Confirm both PCs are on the same Private clinic network and the main PC is running.'
    }

    Write-Host ''
    if ($apiReady) {
        Write-Host '[READY] This PC is configured and verified against the clinic API.' -ForegroundColor Green
        Write-Host 'Open Vet med and sign in with the employee account created by the primary manager.'
    } else {
        Write-Warning '[CONFIGURED - NOT VERIFIED] Network settings were saved, but the clinic API is not confirmed ready.'
        Write-Warning 'Do not treat this PC as connected until the clinic server is running and the join check succeeds.'
        exit 2
    }
}
finally {
    Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
}
