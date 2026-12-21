#requires -RunAsAdministrator
# Run once from an elevated PowerShell window on the clinic server PC.
param([string]$EnvFile = 'apps/server/.env')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
$EnvPath = Join-Path $Root $EnvFile
if (!(Test-Path $EnvPath)) { throw "Missing $EnvPath. Copy .env.example to apps/server/.env and set the database password." }

# Stop the existing API before pip can replace libraries loaded by its process.
$EarlyExistingTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
if ($EarlyExistingTask -and $EarlyExistingTask.State -in @('Running', 'Queued')) {
  Write-Host 'Stopping VetMed API before updating Python dependencies...' -ForegroundColor Cyan
  Stop-ScheduledTask -TaskName 'VetMed API'
  $EarlyStopConfirmed = $false
  for ($attempt = 1; $attempt -le 30; $attempt++) {
    $CurrentTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
    if (!$CurrentTask -or $CurrentTask.State -notin @('Running', 'Queued')) {
      $EarlyStopConfirmed = $true
      break
    }
    Start-Sleep -Seconds 1
  }
  if (!$EarlyStopConfirmed) {
    throw 'The existing VetMed API did not stop within 30 seconds. Python dependencies were not updated.'
  }
}

$earlyListeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
if ($earlyListeners.Count -gt 0) {
  $listenerOwners = ($earlyListeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
  throw "A process still listens on Vet med API port 8765 (PID: $listenerOwners). Python dependencies were not updated."
}

$PythonLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
if (!$PythonLauncher) { throw 'Install Python 3.14.11 or newer 3.14 and enable the py launcher first.' }
& $PythonLauncher.Source -3.14 -c 'import sys; raise SystemExit(0 if (3,14,11) <= sys.version_info[:3] < (3,15) else 1)' *> $null
if ($LASTEXITCODE -ne 0) { throw 'Vet med Local V1 requires the CPython 3.14 runtime. Run the official first-run setup to install the verified Python 3.14.11 runtime.' }
$VenvDirectory = Join-Path $Server '.venv'
$Python = Join-Path $VenvDirectory 'Scripts\python.exe'
$rebuildVenv = $false
if (Test-Path -LiteralPath $Python -PathType Leaf) {
  $existingVersionOutput = @(& $Python -c 'import sys; print(chr(46).join(map(str, sys.version_info[:2])))' 2>&1)
  $existingVersionExitCode = $LASTEXITCODE
  $existingVersion = ''
  if ($existingVersionExitCode -eq 0 -and $existingVersionOutput.Count -gt 0) {
    $existingVersion = ($existingVersionOutput -join '').Trim()
  }
  if ($existingVersionExitCode -ne 0 -or $existingVersion -cne '3.14') { $rebuildVenv = $true }
}
if ($rebuildVenv -and (Test-Path -LiteralPath $VenvDirectory)) {
  Remove-Item -LiteralPath $VenvDirectory -Recurse -Force
  if (Test-Path -LiteralPath $VenvDirectory) { throw 'Could not safely replace the old Python environment. Clinic data was not changed.' }
}
if (!(Test-Path -LiteralPath $Python -PathType Leaf)) {
  & $PythonLauncher.Source -3.14 -m venv $VenvDirectory
  if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Could not create the Python 3.14 Vet med environment.' }
}
$venvVersionOutput = @(& $Python -c 'import sys; print(chr(46).join(map(str, sys.version_info[:3])))' 2>&1)
$venvVersionExitCode = $LASTEXITCODE
$venvVersion = ''
if ($venvVersionExitCode -eq 0 -and $venvVersionOutput.Count -gt 0) {
  $venvVersion = ($venvVersionOutput -join '').Trim()
}
if ($venvVersionExitCode -ne 0 -or [string]::IsNullOrWhiteSpace($venvVersion)) {
  $versionDetails = ($venvVersionOutput -join [Environment]::NewLine).Trim()
  throw "Could not read the Vet med Python environment version (exit code $venvVersionExitCode). $versionDetails"
}
& $Python -c 'import sys; raise SystemExit(0 if (3,14,11) <= sys.version_info[:3] < (3,15) else 1)' *> $null
$venvVersionExitCode = $LASTEXITCODE
if ($venvVersionExitCode -ne 0) { throw "The Vet med virtual environment must run Python 3.14.11 or newer 3.14 (detected '$venvVersion')." }
& $Python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'pip upgrade failed.' }
& $Python -m pip install -r (Join-Path $Server 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Vet med Python dependencies installation failed.' }
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
if ([string]::IsNullOrWhiteSpace($env:VETMED_ENV) -or $env:VETMED_ENV.Trim().ToLowerInvariant() -ne 'production') {
  throw 'The Windows API service requires VETMED_ENV=production. Refusing to install or start in development mode.'
}
$env:VETMED_ENV = 'production'
if (!$env:VETMED_DATABASE_URL -or !$env:VETMED_DATABASE_URL.StartsWith('postgresql')) { throw 'Set VETMED_DATABASE_URL to the PostgreSQL instance. SQLite is not supported for multi-PC production.' }

$DataDir = $env:VETMED_DATA_DIR
if (!$DataDir) { $DataDir = Join-Path $Server 'data' }
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $DataDir 'uploads') | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $DataDir 'logs') | Out-Null

# Stop an existing API process before applying migrations or replacing the
# scheduled task. This keeps schema changes away from live clinic requests and
# makes re-running the installer after a TLS/configuration change deterministic.
$ExistingTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
if ($ExistingTask -and $ExistingTask.State -in @('Running', 'Queued')) {
  Write-Host 'Stopping the existing VetMed API task before updating the server...' -ForegroundColor Cyan
  Stop-ScheduledTask -TaskName 'VetMed API'
  $Stopped = $false
  for ($attempt = 1; $attempt -le 30; $attempt++) {
    $CurrentTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
    if (!$CurrentTask -or $CurrentTask.State -notin @('Running', 'Queued')) {
      $Stopped = $true
      break
    }
    Start-Sleep -Seconds 1
  }
  if (!$Stopped) {
    throw 'The existing VetMed API task did not stop within 30 seconds. No database migration was started.'
  }
}
$remainingListeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
if ($remainingListeners.Count -gt 0) {
  $listenerOwners = ($remainingListeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
  throw "A process still listens on Vet med API port 8765 (PID: $listenerOwners). No database migration was started."
}

# The in-app backup target must be explicitly configured and writable by the
# restricted LocalService API identity. Never create a silent fallback on the
# Windows system drive.
if ($env:VETMED_BACKUP_DIR) {
  try { $BackupDir = [IO.Path]::GetFullPath($env:VETMED_BACKUP_DIR) }
  catch { throw "Invalid VETMED_BACKUP_DIR: $($env:VETMED_BACKUP_DIR)" }
  if ($BackupDir.StartsWith('\\')) {
    throw 'VETMED_BACKUP_DIR must be a local NTFS drive. Network shares are not supported by the LocalService API identity.'
  }
  $BackupDriveRoot = [IO.Path]::GetPathRoot($BackupDir)
  $SystemDriveRoot = [IO.Path]::GetPathRoot($env:SystemDrive + [IO.Path]::DirectorySeparatorChar)
  if (!$BackupDriveRoot -or $BackupDriveRoot -ieq $SystemDriveRoot) {
    throw 'VETMED_BACKUP_DIR must be on a separate local drive, not the Windows system drive.'
  }
  if ($BackupDir.Length -ge 3 -and $BackupDir[1] -eq ':' -and $BackupDir[2] -eq [IO.Path]::DirectorySeparatorChar) {
    try { $BackupDrive = [System.IO.DriveInfo]::new($BackupDriveRoot) }
    catch { throw "Could not inspect backup drive $BackupDriveRoot" }
    if (!$BackupDrive.IsReady) { throw "Backup drive $BackupDriveRoot is not ready. Connect it before installing the API task." }
    if ($BackupDrive.DriveFormat -ine 'NTFS') {
      throw "Backup drive $BackupDriveRoot must use NTFS so LocalService access can be secured with Windows ACLs (detected: $($BackupDrive.DriveFormat))."
    }
  }
  New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
  & icacls.exe $BackupDir /grant '*S-1-5-19:(OI)(CI)M' /T /C | Out-Null
  if ($LASTEXITCODE -ne 0) {
    throw 'Could not grant the VetMed API LocalService identity access to the backup folder. The backup destination was not enabled.'
  }
} else {
  Write-Warning 'VETMED_BACKUP_DIR is not configured. In-app backup creation remains disabled until a separate backup destination is configured and the API task is restarted.'
}

# Run the API as the built-in, non-administrative LocalService identity rather
# than LocalSystem. Grant it only path traversal, read/execute on program files,
# and modify access to clinic data/logs and the configured backup destination.
$ServiceSid = '*S-1-5-19' # NT AUTHORITY\LOCAL SERVICE
$AppsRoot = Join-Path $Root 'apps'
foreach ($Directory in @($Root, $AppsRoot)) {
  & icacls.exe $Directory /grant "${ServiceSid}:(RX)" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Could not grant LocalService directory traversal access to $Directory." }
}
& icacls.exe $Server /grant "${ServiceSid}:(OI)(CI)RX" /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not grant LocalService read access to the server files.' }

# The installer deliberately protects .env from ordinary users and grants
# access only to SYSTEM and Administrators. The API task runs as LocalService,
# so grant that service identity read-only access explicitly after the recursive
# server ACL pass; inheritable directory ACEs do not repair a protected file DACL.
if (!(Test-Path -LiteralPath $EnvPath -PathType Leaf)) {
  throw "The Vet med service environment file is missing: $EnvPath"
}
& icacls.exe $EnvPath /grant "${ServiceSid}:R" | Out-Null
if ($LASTEXITCODE -ne 0) {
  throw "Could not grant LocalService read-only access to the Vet med service environment file: $EnvPath"
}

# The TLS directory is deliberately protected from normal users as well.
# Explicitly grant only the runtime server certificate and key to LocalService;
# the CA signing key remains denied below.
$TlsCertificateDirectory = Join-Path $Server 'certs'
$TlsCertificate = Join-Path $TlsCertificateDirectory 'vetmed-server.crt.pem'
$TlsPrivateKey = Join-Path $TlsCertificateDirectory 'vetmed-server.key.pem'
$TlsRootCertificate = Join-Path $TlsCertificateDirectory 'vetmed-root-ca.crt.pem'
$HasTlsCertificate = Test-Path -LiteralPath $TlsCertificate -PathType Leaf
$HasTlsPrivateKey = Test-Path -LiteralPath $TlsPrivateKey -PathType Leaf
$HasTlsRootCertificate = Test-Path -LiteralPath $TlsRootCertificate -PathType Leaf
if ($HasTlsCertificate -ne $HasTlsPrivateKey) {
  throw 'The Vet med TLS server certificate/key pair is incomplete. Restore both files before registering the API task.'
}
if ($HasTlsCertificate -and !$HasTlsRootCertificate) {
  throw 'The Vet med clinic root CA certificate is missing. Restore it before registering the API task.'
}
if ($HasTlsCertificate) {
  & icacls.exe $TlsCertificateDirectory /grant "${ServiceSid}:(RX)" | Out-Null
  if ($LASTEXITCODE -ne 0) {
    throw 'Could not grant LocalService directory traversal/read access to the TLS certificate directory.'
  }
  # Runtime preflight verifies the server certificate against this public CA
  # certificate. Grant read access to it, but never to the CA signing key.
  foreach ($TlsFile in @($TlsCertificate, $TlsPrivateKey, $TlsRootCertificate)) {
    & icacls.exe $TlsFile /grant "${ServiceSid}:R" | Out-Null
    if ($LASTEXITCODE -ne 0) {
      throw "Could not grant LocalService read access to the required TLS file: $TlsFile"
    }
  }
}

& icacls.exe $PSScriptRoot /grant "${ServiceSid}:(OI)(CI)RX" /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not grant LocalService read access to the service scripts.' }
& icacls.exe $DataDir /grant "${ServiceSid}:(OI)(CI)M" /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not grant LocalService write access to the clinic data and log directory.' }

# The API needs the TLS server key, but must never be able to read the clinic
# CA signing key. An explicit deny overrides the broader server read grant.
$CaPrivateKey = Join-Path $Server 'certs\vetmed-root-ca.key.pem'
if (Test-Path -LiteralPath $CaPrivateKey -PathType Leaf) {
  & icacls.exe $CaPrivateKey /deny "${ServiceSid}:R" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw 'Could not keep the clinic CA signing key inaccessible to the API service identity.' }
}

Set-Location $Server
$MigrationSecretFile = Join-Path (Join-Path $Root 'secrets') 'database-migration-url.secret'
if (Test-Path -LiteralPath $MigrationSecretFile -PathType Leaf) {
  $MigrationUrl = (Get-Content -LiteralPath $MigrationSecretFile -Raw).Trim()
  if (!$MigrationUrl.StartsWith('postgresql')) { throw 'The protected migration database URL is invalid.' }
  $PreviousMigrationUrl = $env:VETMED_MIGRATION_DATABASE_URL
  try {
    $env:VETMED_MIGRATION_DATABASE_URL = $MigrationUrl
    & $Python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Database migration failed using the protected migration credential.' }
  }
  finally {
    $env:VETMED_MIGRATION_DATABASE_URL = $PreviousMigrationUrl
    $MigrationUrl = $null
  }
} elseif ($env:VETMED_ENV -eq 'production') {
  throw 'The protected migration credential is missing. Refusing to run production database migrations as the runtime API user.'
} else {
  & $Python -m alembic upgrade head
  if ($LASTEXITCODE -ne 0) { throw 'Database migration failed. Check PostgreSQL connectivity and credentials.' }
}
$ServiceScript = Join-Path $PSScriptRoot 'run-api-service.ps1'
$PowerShellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
if (!(Test-Path -LiteralPath $PowerShellExe -PathType Leaf)) {
  throw "Windows PowerShell executable was not found at the expected system path: $PowerShellExe"
}
$Arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $ServiceScript + '" -EnvFile "' + $EnvFile + '"'
$Action = New-ScheduledTaskAction -Execute $PowerShellExe -Argument $Arguments -WorkingDirectory $Server
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Principal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\LOCAL SERVICE' -LogonType ServiceAccount -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 2) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'VetMed API' -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description 'Starts the local-first Vet med clinic API after Windows boots.' -Force | Out-Null
Start-ScheduledTask -TaskName 'VetMed API'
Start-Sleep -Seconds 4
$Task = Get-ScheduledTask -TaskName 'VetMed API'
Write-Host "Vet med API task registered. Current state: $($Task.State)" -ForegroundColor Green
Write-Host 'Check /health/ready on the server. For LAN access, create/trust the Vet med CA certificate and open TCP 8765 on the Private profile.'
