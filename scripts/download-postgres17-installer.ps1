# Download and verify the official PostgreSQL 17 EDB Windows x64 installer.
# This script is shared by CI and the customer's first-run provisioning flow.
# It downloads only; it never installs, stops, upgrades, or removes a database.
[CmdletBinding()]
param(
    [string]$DownloadDirectory = '',
    [switch]$SetGitHubEnvironment
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProgressPreference = 'SilentlyContinue'

$installerVersion = '17.12-3'
$installerName = "postgresql-$installerVersion-windows-x64.exe"
$installerUrl = "https://get.enterprisedb.com/postgresql/$installerName"
$checksumUrl = "$installerUrl.sha256"
$expectedSha256 = 'e738477a0391b4c1c65a15ab1fc192b500262dd12a8e8dbeb49676c5ff73544e'

if ([string]::IsNullOrWhiteSpace($DownloadDirectory)) {
    if (![string]::IsNullOrWhiteSpace($env:RUNNER_TEMP)) {
        $DownloadDirectory = Join-Path $env:RUNNER_TEMP 'vetmed-postgresql17-installer'
    } else {
        $DownloadDirectory = Join-Path $env:ProgramData 'VetMed\downloads'
    }
}

$DownloadDirectory = [IO.Path]::GetFullPath($DownloadDirectory)
$null = New-Item -ItemType Directory -Force -Path $DownloadDirectory
$installerPath = Join-Path $DownloadDirectory $installerName
$checksumPath = Join-Path $DownloadDirectory "$installerName.sha256"

Write-Host "[Vet med] Downloading the official PostgreSQL $installerVersion installer from EDB."
try {
    Invoke-WebRequest -Uri $checksumUrl -OutFile $checksumPath -UseBasicParsing
} catch {
    throw "Could not download the official EDB SHA-256 manifest from $checksumUrl. $($_.Exception.Message)"
}

$checksumText = Get-Content -LiteralPath $checksumPath -Raw
$checksumMatch = [regex]::Match($checksumText, '(?im)^\s*([a-f0-9]{64})\s+[* ]?.*$')
if (!$checksumMatch.Success) {
    throw 'The EDB SHA-256 manifest has an unexpected format.'
}
$publishedSha256 = $checksumMatch.Groups[1].Value.ToLowerInvariant()
if ($publishedSha256 -cne $expectedSha256) {
    throw "The EDB published checksum changed for $installerName. Expected $expectedSha256 but received $publishedSha256. Update the pinned release deliberately before continuing."
}

if (!(Test-Path -LiteralPath $installerPath -PathType Leaf)) {
    try {
        Invoke-WebRequest -Uri $installerUrl -OutFile $installerPath -UseBasicParsing
    } catch {
        Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
        throw "Could not download the official EDB installer from $installerUrl. $($_.Exception.Message)"
    }
}

$installer = Get-Item -LiteralPath $installerPath
if ($installer.Length -lt 100MB -or $installer.Length -gt 600MB) {
    throw "The downloaded PostgreSQL installer has an unexpected size ($($installer.Length) bytes)."
}

$hash = (Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($hash -cne $expectedSha256 -or $hash -cne $publishedSha256) {
    throw "The downloaded PostgreSQL installer SHA-256 does not match EDB's published checksum. Expected $expectedSha256; actual $hash."
}

$signature = Get-AuthenticodeSignature -FilePath $installerPath
if ($signature.Status -ne 'Valid') {
    throw "The downloaded PostgreSQL installer signature is not valid: $($signature.Status)"
}
if (
    !$signature.SignerCertificate -or
    $signature.SignerCertificate.Subject -notmatch '(?i)CN=EnterpriseDB Corporation'
) {
    $subject = if ($signature.SignerCertificate) { $signature.SignerCertificate.Subject } else { '<missing signer certificate>' }
    throw "The downloaded PostgreSQL installer is not signed by the expected EnterpriseDB Corporation publisher: $subject"
}

Write-Host "[PASS] EDB PostgreSQL $installerVersion installer checksum and Authenticode signature verified." -ForegroundColor Green
Write-Host "[INFO] SHA-256: $hash"

if ($SetGitHubEnvironment) {
    if ([string]::IsNullOrWhiteSpace($env:GITHUB_ENV)) {
        throw 'GITHUB_ENV is not available; cannot pass the verified installer path to the first-run test.'
    }
    [IO.File]::AppendAllText(
        $env:GITHUB_ENV,
        "VETMED_POSTGRES_INSTALLER_PATH=$installerPath$([Environment]::NewLine)",
        [Text.Encoding]::UTF8
    )
}

# Return exactly one pipeline value so first-run provisioning can capture it.
Write-Output $installerPath
