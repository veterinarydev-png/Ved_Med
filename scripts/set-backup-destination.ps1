#requires -RunAsAdministrator
[CmdletBinding()]
param(
    [string]$Destination = '',
    [switch]$AutoDetect
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($AutoDetect -and ![string]::IsNullOrWhiteSpace($Destination)) {
    throw 'Use either -AutoDetect or -Destination, not both.'
}
if (!$AutoDetect -and [string]::IsNullOrWhiteSpace($Destination)) {
    throw 'Specify -Destination "E:\VetMedBackups" or use -AutoDetect after connecting a separate drive.'
}

$InstallRoot = Join-Path $env:ProgramData 'VetMed'
$ServerRoot = Join-Path $InstallRoot 'apps\server'
$EnvironmentFile = Join-Path $ServerRoot '.env'
if (!(Test-Path -LiteralPath $EnvironmentFile -PathType Leaf)) {
    throw "Vet med server settings are missing: $EnvironmentFile"
}

# Validate the scheduled task before touching the selected drive or .env.
$ApiTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
if (!$ApiTask) {
    throw 'Vet med API scheduled task is missing. Run the first-run server setup before configuring backups.'
}
$ApiWasRunning = $ApiTask.State -in @('Running', 'Queued')

$SystemDriveRoot = [IO.Path]::GetPathRoot($env:SystemDrive + '\')
if ($AutoDetect) {
    $candidate = Get-CimInstance -ClassName Win32_LogicalDisk -ErrorAction Stop |
        Where-Object {
            $_.DeviceID -and
            ($_.DriveType -in @(2, 3)) -and
            ($_.FileSystem -eq 'NTFS') -and
            ($_.DeviceID + '\') -ine $SystemDriveRoot -and
            [uint64]$_.FreeSpace -ge 2GB
        } |
        Sort-Object @{Expression={ if ($_.DriveType -eq 2) { 0 } else { 1 } }}, @{Expression={ [uint64]$_.FreeSpace }; Descending=$true} |
        Select-Object -First 1
    if (!$candidate) {
        throw 'No separate removable/fixed NTFS drive with at least 2 GiB free space was detected. Connect a USB drive or specify -Destination manually.'
    }
    $Destination = Join-Path ($candidate.DeviceID + '\') 'VetMedBackups'
    Write-Host "Selected backup drive $($candidate.DeviceID) ($([math]::Round([uint64]$candidate.FreeSpace / 1GB, 2)) GiB free)." -ForegroundColor Cyan
}

try {
    $BackupDirectory = [IO.Path]::GetFullPath($Destination).TrimEnd('\')
} catch {
    throw "Invalid backup destination: $Destination"
}
if ([string]::IsNullOrWhiteSpace($BackupDirectory)) {
    throw 'The backup destination cannot be a drive root.'
}
if ($BackupDirectory.StartsWith('\\')) {
    throw 'Network shares are not supported by this LocalService-only helper. Use a local removable or fixed NTFS drive.'
}
$BackupDriveRoot = [IO.Path]::GetPathRoot($BackupDirectory)
if (!$BackupDriveRoot -or $BackupDriveRoot -ieq $SystemDriveRoot) {
    throw 'The backup destination must be on a drive separate from the Windows system/data drive.'
}
try {
    $BackupDrive = [System.IO.DriveInfo]::new($BackupDriveRoot)
} catch {
    throw "Could not inspect backup drive $BackupDriveRoot"
}
if (!$BackupDrive.IsReady -or $BackupDrive.DriveType -notin @([IO.DriveType]::Fixed, [IO.DriveType]::Removable)) {
    throw "Backup drive $BackupDriveRoot is not a ready local fixed/removable drive."
}
if ($BackupDrive.DriveFormat -ine 'NTFS') {
    throw "Backup drive $BackupDriveRoot must use NTFS so LocalService access can be secured with Windows ACLs (detected: $($BackupDrive.DriveFormat))."
}
if ($BackupDrive.AvailableFreeSpace -lt 2GB) {
    throw 'Backup destination has less than 2 GiB free. Free space before enabling backups.'
}

# Prepare and secure the destination before stopping the live API.
New-Item -ItemType Directory -Force -Path $BackupDirectory | Out-Null
& icacls.exe $BackupDirectory /grant '*S-1-5-19:(OI)(CI)M' /T /C | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Could not grant the Vet med LocalService identity write access to $BackupDirectory."
}

$existingLines = [IO.File]::ReadAllLines($EnvironmentFile)
$updatedLines = New-Object 'System.Collections.Generic.List[string]'
$backupSettingWritten = $false
$backupBackendWritten = $false
foreach ($line in $existingLines) {
    if ($line -match '^\s*VETMED_BACKUP_DIR\s*=') {
        if (!$backupSettingWritten) {
            $updatedLines.Add("VETMED_BACKUP_DIR=$BackupDirectory")
            $backupSettingWritten = $true
        }
    } elseif ($line -match '^\s*VETMED_BACKUP_STORAGE_BACKEND\s*=') {
        if (!$backupBackendWritten) {
            $updatedLines.Add('VETMED_BACKUP_STORAGE_BACKEND=local')
            $backupBackendWritten = $true
        }
    } else {
        $updatedLines.Add($line)
    }
}
if (!$backupSettingWritten) { $updatedLines.Add("VETMED_BACKUP_DIR=$BackupDirectory") }
if (!$backupBackendWritten) { $updatedLines.Add('VETMED_BACKUP_STORAGE_BACKEND=local') }

$tempEnvironmentFile = $EnvironmentFile + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
$backupEnvironmentFile = $EnvironmentFile + '.' + [guid]::NewGuid().ToString('N') + '.bak'
$environmentReplaced = $false
$apiStopped = $false
$setupIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
try { $setupSid = $setupIdentity.User.Value } finally { $setupIdentity.Dispose() }

try {
    if ($ApiWasRunning) {
        Stop-ScheduledTask -TaskName 'VetMed API'
        $deadline = [DateTime]::UtcNow.AddSeconds(30)
        do {
            $current = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
            if (!$current -or $current.State -notin @('Running', 'Queued')) { $apiStopped = $true; break }
            Start-Sleep -Seconds 1
        } while ([DateTime]::UtcNow -lt $deadline)
        if (!$apiStopped) {
            throw 'Vet med API did not stop in 30 seconds. No environment settings were changed.'
        }
    }
    $remainingListeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
    if ($remainingListeners.Count -gt 0) {
        $listenerOwners = ($remainingListeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
        throw "A process still listens on Vet med API port 8765 (PID: $listenerOwners). No environment settings were changed."
    }

    [IO.File]::WriteAllLines($tempEnvironmentFile, $updatedLines, (New-Object System.Text.UTF8Encoding($false)))
    & icacls.exe $tempEnvironmentFile /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' '*S-1-5-19:R' "*${setupSid}:F" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not secure the updated Vet med environment file.'
    }

    # File.Replace is atomic on this same-volume NTFS destination and keeps the
    # previous environment as a protected rollback file until the API is healthy.
    [IO.File]::Replace($tempEnvironmentFile, $EnvironmentFile, $backupEnvironmentFile)
    $environmentReplaced = $true

    if ($ApiWasRunning) {
        Start-ScheduledTask -TaskName 'VetMed API'
        $deadline = [DateTime]::UtcNow.AddSeconds(120)
        $apiReady = $false
        $lastError = 'No response'
        while ([DateTime]::UtcNow -lt $deadline) {
            try {
                $health = Invoke-RestMethod -Uri 'https://vetmed.local:8765/health/ready' -TimeoutSec 5 -UseBasicParsing
                if ($health.status -eq 'ready' -and $health.database -eq 'reachable' -and $health.storage -eq 'writable') {
                    $apiReady = $true
                    break
                }
                $lastError = 'The API returned an unexpected readiness response.'
            } catch {
                $lastError = $_.Exception.Message
            }
            Start-Sleep -Seconds 2
        }
        if (!$apiReady) {
            throw "Vet med API did not become healthy with the new backup destination. Last error: $lastError"
        }
    }

    if (Test-Path -LiteralPath $backupEnvironmentFile) {
        Remove-Item -LiteralPath $backupEnvironmentFile -Force
    }
} catch {
    $failure = $_
    $rollbackSucceeded = !$environmentReplaced
    if ($environmentReplaced -and (Test-Path -LiteralPath $backupEnvironmentFile -PathType Leaf)) {
        try {
            if ($ApiWasRunning) {
                Stop-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
                $rollbackStopped = $false
                $rollbackDeadline = [DateTime]::UtcNow.AddSeconds(30)
                do {
                    $rollbackTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
                    if (!$rollbackTask -or $rollbackTask.State -notin @('Running', 'Queued')) {
                        $rollbackStopped = $true
                        break
                    }
                    Start-Sleep -Seconds 1
                } while ([DateTime]::UtcNow -lt $rollbackDeadline)
                if (!$rollbackStopped) {
                    throw 'The Vet med API task could not be stopped for configuration rollback.'
                }
                $rollbackListeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
                if ($rollbackListeners.Count -gt 0) {
                    $rollbackOwners = ($rollbackListeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
                    throw "A process still listens on TCP/8765 (PID: $rollbackOwners). The previous .env was preserved at '$backupEnvironmentFile'; no live configuration file was replaced."
                }
            }
            $failedEnvironmentFile = $EnvironmentFile + '.' + [guid]::NewGuid().ToString('N') + '.failed'
            [IO.File]::Replace($backupEnvironmentFile, $EnvironmentFile, $failedEnvironmentFile)
            Remove-Item -LiteralPath $failedEnvironmentFile -Force -ErrorAction SilentlyContinue
            $rollbackSucceeded = $true
            Write-Warning 'The new backup configuration was rolled back to the previous .env file.'
        } catch {
            $rollbackSucceeded = $false
            Write-Warning "Automatic .env rollback failed. Preserve '$backupEnvironmentFile'. Do not restart the API until its state and configuration have been checked: $($_.Exception.Message)"
        }
    }
    if ($ApiWasRunning -and $rollbackSucceeded) {
        try {
            Start-ScheduledTask -TaskName 'VetMed API'
            $rollbackApiReady = $false
            $rollbackLastError = 'No response'
            $rollbackHealthDeadline = [DateTime]::UtcNow.AddSeconds(120)
            while ([DateTime]::UtcNow -lt $rollbackHealthDeadline) {
                try {
                    $rollbackHealth = Invoke-RestMethod -Uri 'https://vetmed.local:8765/health/ready' -TimeoutSec 5 -UseBasicParsing
                    if ($rollbackHealth.status -eq 'ready' -and $rollbackHealth.database -eq 'reachable' -and $rollbackHealth.storage -eq 'writable') {
                        $rollbackApiReady = $true
                        break
                    }
                    $rollbackLastError = 'The previous configuration returned an unexpected readiness response.'
                } catch {
                    $rollbackLastError = $_.Exception.Message
                }
                Start-Sleep -Seconds 2
            }
            if (!$rollbackApiReady) {
                Write-Warning "The previous .env was restored and the API task was started, but the API did not become healthy within 120 seconds. Last error: $rollbackLastError"
            } else {
                Write-Warning 'The previous .env was restored and the Vet med API passed its HTTPS readiness check.'
            }
        } catch {
            Write-Warning "The API was previously running but could not be restarted or verified after rollback: $($_.Exception.Message)"
        }
    } elseif ($ApiWasRunning -and !$rollbackSucceeded) {
        Write-Warning 'The previous API was running, but automatic rollback was not completed. The service was not restarted against an uncertain .env file.'
    }
    throw $failure
} finally {
    if (Test-Path -LiteralPath $tempEnvironmentFile) {
        Remove-Item -LiteralPath $tempEnvironmentFile -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $backupEnvironmentFile) {
        # Keep a backup only when rollback itself failed; otherwise remove it.
        try {
            $currentText = [IO.File]::ReadAllText($EnvironmentFile)
            $backupText = [IO.File]::ReadAllText($backupEnvironmentFile)
            if ($currentText -eq $backupText) {
                Remove-Item -LiteralPath $backupEnvironmentFile -Force -ErrorAction SilentlyContinue
            }
        } catch {
            Write-Warning "Could not inspect the temporary .env rollback file '$backupEnvironmentFile'. Preserve it and verify the current configuration manually: $($_.Exception.Message)"
        }
    }
}

Write-Host ''
Write-Host '[READY] Local encrypted backup destination configured.' -ForegroundColor Green
Write-Host "Backup path: $BackupDirectory"
if ($ApiWasRunning) {
    Write-Host 'Vet med API restarted and passed its HTTPS readiness check with the new settings.'
} else {
    Write-Warning 'The Vet med API was already stopped and was left stopped. Start the VetMed API task to apply the new destination.'
}
Write-Host 'Refresh Backup & Recovery inside the desktop app and verify that the destination is available and writable.'
Write-Host 'Connect this drive before creating backups. If it is unplugged, backup creation will be disabled rather than falling back to the Windows system drive.'
