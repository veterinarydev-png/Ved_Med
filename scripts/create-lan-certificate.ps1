param(
  [string]$DnsName = 'vetmed.local',
  [Parameter(Mandatory=$true)][string]$ServerIp,
  [switch]$ForceRotate
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
if (!(Test-Path (Join-Path $Server '.venv\Scripts\python.exe'))) { throw 'Run scripts/start-server.ps1 or start-dev.ps1 once to prepare the Python environment.' }
$Python = Join-Path $Server '.venv\Scripts\python.exe'
$CertDir = Join-Path $Server 'certs'
$ExistingRoot = Join-Path $CertDir 'vetmed-root-ca.crt.pem'
if ((Test-Path $ExistingRoot) -and !$ForceRotate) {
  throw 'A clinic CA already exists. Do not regenerate it casually: clients would stop trusting the API. Use -ForceRotate only when deliberately rotating the CA and prepared to reinstall trust on every client.'
}
if ($ForceRotate -and (Test-Path $ExistingRoot)) {
  Write-Warning 'CA rotation invalidates trust on all existing clients. Reinstall the new root certificate on every client and rebuild/retest TLS connections.'
}
& $Python -m app.tls --output $CertDir --dns-name $DnsName --server-ip $ServerIp
if ($LASTEXITCODE -ne 0) { throw 'Certificate generation failed.' }
# Restrict server and CA private keys to this account, local Administrators and SYSTEM.
& icacls.exe $CertDir /inheritance:r | Out-Null
$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $CertDir /grant:r "${Identity}:(OI)(CI)F" 'SYSTEM:(OI)(CI)F' 'Administrators:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Failed to restrict private certificate folder permissions.' }
Write-Warning 'Protect apps/server/certs/vetmed-root-ca.key.pem. Never copy this CA private key to client PCs.'
