#requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$CaCertificate
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if (!(Test-Path -LiteralPath $CaCertificate -PathType Leaf)) {
    throw "CA certificate not found: $CaCertificate"
}

$resolvedCertificate = (Resolve-Path -LiteralPath $CaCertificate -ErrorAction Stop).Path
$certificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($resolvedCertificate)
try {
    Import-Module (Join-Path $PSScriptRoot 'VetMedCertificateTrust.psm1') -Force -ErrorAction Stop
    $null = Install-VetMedRootCertificate -CertificatePath $resolvedCertificate -ExpectedThumbprint $certificate.Thumbprint
}
finally {
    $certificate.Dispose()
}
