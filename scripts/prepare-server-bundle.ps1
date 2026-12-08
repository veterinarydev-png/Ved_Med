[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Root = Split-Path -Parent $PSScriptRoot
$Destination = Join-Path $Root 'apps\desktop\src-tauri\resources\server-package'
$ServerSource = Join-Path $Root 'apps\server'
$ScriptsSource = Join-Path $Root 'scripts'

if (!(Test-Path (Join-Path $ServerSource 'app\main.py'))) {
    throw 'Vet med API source tree is incomplete; cannot prepare the installer server payload.'
}
if (Test-Path $Destination) {
    Remove-Item -LiteralPath $Destination -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $Destination | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $Destination 'apps') | Out-Null

$BundledServer = Join-Path $Destination 'apps\server'
New-Item -ItemType Directory -Force -Path $BundledServer | Out-Null
Copy-Item -LiteralPath (Join-Path $ServerSource 'app') -Destination $BundledServer -Recurse -Force
Copy-Item -LiteralPath (Join-Path $ServerSource 'migrations') -Destination $BundledServer -Recurse -Force
Copy-Item -LiteralPath (Join-Path $ServerSource 'alembic.ini') -Destination $BundledServer -Force
Copy-Item -LiteralPath (Join-Path $ServerSource 'requirements.txt') -Destination $BundledServer -Force
$BundledScripts = Join-Path $Destination 'scripts'
New-Item -ItemType Directory -Force -Path $BundledScripts | Out-Null
$ScriptNames = @(
    'VetMedCertificateTrust.psm1',
    'first-run-local-server.ps1',
    'install-api-task.ps1',
    'load-server-env.ps1',
    'run-api-service.ps1',
    'allow-lan-api.ps1',
    'join-clinic.ps1',
    'restore-backup.ps1',
    'set-backup-destination.ps1',
    'renew-lan-server-certificate.ps1',
    'assert-postgres17-install-safe.ps1',
    'download-postgres17-installer.ps1',
    'download-python314-installer.ps1',
    'show-bootstrap-token.ps1'
)
foreach ($Name in $ScriptNames) {
    $Source = Join-Path $ScriptsSource $Name
    if (!(Test-Path $Source)) { throw "Required installer server script is missing: $Source" }
    Copy-Item -LiteralPath $Source -Destination $BundledScripts -Force
}
Write-Host "Prepared self-contained Vet med server payload: $Destination" -ForegroundColor Green
