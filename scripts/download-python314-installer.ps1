# Download and verify the official Python 3.14 Windows x64 installer from python.org.
# Shared by first-run provisioning. It downloads and verifies only; it never
# installs, upgrades, or removes anything. No package manager is involved.
#
# Python 3.14.11 is the current 3.14 maintenance release and the minimum supported security-fixed runtime.
[CmdletBinding()]
param(
    [string]$DownloadDirectory = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProgressPreference = 'SilentlyContinue'

# Windows PowerShell 5.1 may not negotiate TLS 1.2 by default.
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$pythonVersion = '3.14.11'
$installerName = "python-$pythonVersion-amd64.exe"
$installerUrl = "https://www.python.org/ftp/python/$pythonVersion/$installerName"
# SHA-256 published on Python.org's official 3.14.11 Windows x64 release page.
$expectedSha256 = '6151191bc5710e215e92edd214056313415330105e563c8028b78054539dabae'

if ([string]::IsNullOrWhiteSpace($DownloadDirectory)) {
    $DownloadDirectory = Join-Path $env:ProgramData 'VetMed\downloads'
}
$DownloadDirectory = [IO.Path]::GetFullPath($DownloadDirectory)
$null = New-Item -ItemType Directory -Force -Path $DownloadDirectory
$installerPath = Join-Path $DownloadDirectory $installerName

Write-Host "[Vet med] Downloading the official Python $pythonVersion installer from python.org."
if (!(Test-Path -LiteralPath $installerPath -PathType Leaf)) {
    try {
        Invoke-WebRequest -Uri $installerUrl -OutFile $installerPath -UseBasicParsing
    } catch {
        Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
        throw "Could not download the official Python installer from $installerUrl. $($_.Exception.Message)"
    }
}

$installer = Get-Item -LiteralPath $installerPath
if ($installer.Length -lt 15MB -or $installer.Length -gt 60MB) {
    Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
    throw "The downloaded Python installer has an unexpected size ($($installer.Length) bytes)."
}

$hash = (Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($hash -cne $expectedSha256) {
    Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
    throw "The downloaded Python installer SHA-256 does not match the pinned value. Expected $expectedSha256; actual $hash."
}

$signature = Get-AuthenticodeSignature -FilePath $installerPath
if ($signature.Status -ne 'Valid') {
    Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
    throw "The downloaded Python installer signature is not valid: $($signature.Status)"
}
$signerSubject = if ($signature.SignerCertificate) { [string]$signature.SignerCertificate.Subject } else { '' }
if (!$signerSubject -or $signerSubject -notmatch '(?i)CN\s*=\s*Python Software Foundation') {
    Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
    throw "The downloaded Python installer is not signed by the expected Python Software Foundation publisher: $signerSubject"
}

Write-Host "[PASS] Python $pythonVersion installer checksum and Authenticode signature verified." -ForegroundColor Green
Write-Host "[INFO] SHA-256: $hash"

# Return exactly one pipeline value so first-run provisioning can capture it.
Write-Output $installerPath
