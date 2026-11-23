# Run once from an elevated PowerShell window on the clinic server PC.
param([string]$EnvFile = 'apps/server/.env')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
$EnvPath = Join-Path $Root $EnvFile
if (!(Test-Path $EnvPath)) { throw "Missing $EnvPath. Copy .env.example to apps/server/.env and replace the database password." }
if (!(Get-Command py -ErrorAction SilentlyContinue)) { throw 'Install Python 3.12+ and enable the py launcher first.' }
if (!(Test-Path (Join-Path $Server '.venv'))) { py -3 -m venv (Join-Path $Server '.venv') }
$Python = Join-Path $Server '.venv\Scripts\python.exe'
& $Python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'pip upgrade failed.' }
& $Python -m pip install -r (Join-Path $Server 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Vet med Python dependencies installation failed.' }
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
if (!$env:VETMED_DATABASE_URL -or !$env:VETMED_DATABASE_URL.StartsWith('postgresql')) { throw 'Set VETMED_DATABASE_URL to the PostgreSQL instance. SQLite is not supported for multi-PC production.' }
$DataDir = $env:VETMED_DATA_DIR
if (!$DataDir) { $DataDir = Join-Path $Server 'data' }
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $DataDir 'uploads') | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $DataDir 'logs') | Out-Null

# The in-app backup target must be explicitly configured and accessible to the
# LocalSystem account used by Task Scheduler. Never create a silent fallback on
# the Windows system drive.
if ($env:VETMED_BACKUP_DIR) {
  try { $BackupDir = [IO.Path]::GetFullPath($env:VETMED_BACKUP_DIR) }
  catch { throw "Invalid VETMED_BACKUP_DIR: $($env:VETMED_BACKUP_DIR)" }
  $BackupDriveRoot = [IO.Path]::GetPathRoot($BackupDir)
  $SystemDriveRoot = [IO.Path]::GetPathRoot(($env:SystemDrive + '\\'))
  if (!$BackupDriveRoot -or $BackupDriveRoot -ieq $SystemDriveRoot) {
    throw 'VETMED_BACKUP_DIR must be on a separate mounted drive or a dedicated network share, not the Windows system drive.'
  }
  if ($BackupDriveRoot -match '^[A-Za-z]:\\& icacls.exe $Server /grant 'SYSTEM:(OI)(CI)RX' /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not grant the service account read access to the server files.' }
& icacls.exe $DataDir /grant 'SYSTEM:(OI)(CI)M' /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not grant the service account write access to the data directory.' }
Set-Location $Server
& $Python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Database migration failed. Check PostgreSQL is running and credentials are correct.' }
$ServiceScript = Join-Path $PSScriptRoot 'run-api-service.ps1'
$Arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$ServiceScript`" -EnvFile `"$EnvFile`""
$Action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $Arguments
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Principal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 2) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'VetMed API' -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description 'Starts the local-first Vet med clinic API after Windows boots.' -Force | Out-Null
Start-ScheduledTask -TaskName 'VetMed API'
Start-Sleep -Seconds 4
$Task = Get-ScheduledTask -TaskName 'VetMed API'
Write-Host "Vet med API task registered. Current state: $($Task.State)" -ForegroundColor Green
Write-Host 'Check /health/ready on the server. For LAN access, create/trust the Vet med CA certificate and open TCP 8765 on the Private profile.'
) {
    try { $BackupDrive = [System.IO.DriveInfo]::new($BackupDriveRoot) }
    catch { throw "Could not inspect backup drive $BackupDriveRoot" }
    if (!$BackupDrive.IsReady) { throw "Backup drive $BackupDriveRoot is not ready. Connect it before installing the API task." }
  }
  New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
  & icacls.exe $BackupDir /grant 'SYSTEM:(OI)(CI)M' /T /C | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-Warning 'Could not change backup-folder ACLs. Confirm that the LocalSystem service account can write to VETMED_BACKUP_DIR; exFAT/removable filesystems may not support Windows ACLs.'
  }
} else {
  Write-Warning 'VETMED_BACKUP_DIR is not configured. In-app backup creation will remain disabled until a separate backup destination is configured and the API task is restarted.'
}

# Scheduled task runs as LocalSystem: read/execute application files and modify only data/log files.
& icacls.exe $Server /grant 'SYSTEM:(OI)(CI)RX' /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not grant the service account read access to the server files.' }
& icacls.exe $DataDir /grant 'SYSTEM:(OI)(CI)M' /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not grant the service account write access to the data directory.' }
Set-Location $Server
& $Python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Database migration failed. Check PostgreSQL is running and credentials are correct.' }
$ServiceScript = Join-Path $PSScriptRoot 'run-api-service.ps1'
$Arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$ServiceScript`" -EnvFile `"$EnvFile`""
$Action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $Arguments
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Principal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 2) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'VetMed API' -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description 'Starts the local-first Vet med clinic API after Windows boots.' -Force | Out-Null
Start-ScheduledTask -TaskName 'VetMed API'
Start-Sleep -Seconds 4
$Task = Get-ScheduledTask -TaskName 'VetMed API'
Write-Host "Vet med API task registered. Current state: $($Task.State)" -ForegroundColor Green
Write-Host 'Check /health/ready on the server. For LAN access, create/trust the Vet med CA certificate and open TCP 8765 on the Private profile.'
