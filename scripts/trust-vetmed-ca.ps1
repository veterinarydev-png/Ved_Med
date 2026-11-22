param([Parameter(Mandatory=$true)][string]$CaCertificate)
$ErrorActionPreference = 'Stop'
if (!(Test-Path $CaCertificate)) { throw "CA certificate not found: $CaCertificate" }
certutil.exe -user -addstore Root $CaCertificate
if ($LASTEXITCODE -ne 0) { throw 'Failed to add the Vet med CA to the current user trust store.' }
Write-Host 'Vet med private CA imported for the current Windows user.'
