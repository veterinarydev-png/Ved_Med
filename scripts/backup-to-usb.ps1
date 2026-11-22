[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$Destination,
  [string]$EnvFile = 'apps/server/.env',
  [switch]$AllowFixedDrive
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
$Python = Join-Path $Server '.venv\Scripts\python.exe'
if (!(Test-Path $Python)) { throw 'Python environment missing. Run scripts/install-api-task.ps1 first.' }

# Require an actual mounted drive rather than silently writing a supposed USB backup
# to the system disk because of a typo or an unavailable removable volume.
try { $FullDestination = [IO.Path]::GetFullPath($Destination) }
catch { throw "Invalid backup destination: $Destination" }
$DriveRoot = [IO.Path]::GetPathRoot($FullDestination)
if (!$DriveRoot -or $DriveRoot -notmatch '^[A-Za-z]:\\$') {
  throw 'USB backup destination must be on a mounted Windows drive letter, for example E:\VetMedBackups.'
}
try { $Drive = [System.IO.DriveInfo]::new($DriveRoot) }
catch { throw "Could not inspect destination drive $DriveRoot" }
if (!$Drive.IsReady) { throw "Backup drive $DriveRoot is not ready or is disconnected." }
$SystemDriveRoot = [IO.Path]::GetPathRoot(($env:SystemDrive + '\'))
if ($Drive.Name -ieq $SystemDriveRoot) { throw 'Refusing to write the USB backup to the Windows system drive.' }
if ($Drive.DriveType -ne [IO.DriveType]::Removable) {
  if (!($AllowFixedDrive -and $Drive.DriveType -eq [IO.DriveType]::Fixed)) {
    throw "Drive $DriveRoot is reported as $($Drive.DriveType), not Removable. For an external USB SSD/HDD reported as Fixed, rerun with -AllowFixedDrive after checking the drive physically."
  }
}

New-Item -ItemType Directory -Force -Path $FullDestination | Out-Null
$StartedAt = Get-Date
Set-Location $Server
& $Python -m app.backup_tool create --destination $FullDestination
if ($LASTEXITCODE -ne 0) { throw 'Backup creation failed.' }
$Backup = Get-ChildItem -LiteralPath $FullDestination -Filter '*.vmbak' -File |
  Where-Object { $_.LastWriteTime -ge $StartedAt.AddSeconds(-2) } |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (!$Backup) { throw "Backup command returned, but no new .vmbak file was found in $FullDestination." }
Write-Host "Backup created: $($Backup.FullName)" -ForegroundColor Green
Write-Host 'Verify the backup now. Enter the same passphrase again when prompted.' -ForegroundColor Cyan
& $Python -m app.backup_tool verify --file $Backup.FullName
if ($LASTEXITCODE -ne 0) { throw "The backup file exists but integrity verification failed: $($Backup.FullName). Keep prior backups and investigate before relying on this copy." }
Write-Host 'Encrypted USB backup and integrity verification completed.' -ForegroundColor Green
