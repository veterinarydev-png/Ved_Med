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
        throw 'No separate removable/fixed drive with at least 2 GiB free space was detected. Connect a USB drive or specify -Destination manually.'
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
    throw 'Network shares are not supported by this LocalService-only helper. Use a local removable or fixed drive.'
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
    throw "Backup destination has less than 2 GiB free. Free space before enabling backups."
}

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
if (!$backupSettingWritten) {
    $updatedLines.Add("VETMED_BACKUP_DIR=$BackupDirectory")
}
if (!$backupBackendWritten) {
    $updatedLines.Add('VETMED_BACKUP_STORAGE_BACKEND=local')
}

$tempEnvironmentFile = $EnvironmentFile + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
try {
    [IO.File]::WriteAllLines($tempEnvironmentFile, $updatedLines, (New-Object System.Text.UTF8Encoding($false)))
    & icacls.exe $tempEnvironmentFile /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' '*S-1-5-19:R' | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not secure the updated Vet med environment file.'
    }
    Move-Item -LiteralPath $tempEnvironmentFile -Destination $EnvironmentFile -Force
} finally {
    if (Test-Path -LiteralPath $tempEnvironmentFile) {
        Remove-Item -LiteralPath $tempEnvironmentFile -Force -ErrorAction SilentlyContinue
    }
}

$ApiTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
if (!$ApiTask) {
    throw 'Vet med API scheduled task is missing. Run the first-run server setup before configuring backups.'
}
if ($ApiTask.State -eq 'Running') {
    Stop-ScheduledTask -TaskName 'VetMed API'
    $Stopped = $false
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        $CurrentTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
        if (!$CurrentTask -or $CurrentTask.State -ne 'Running') {
            $Stopped = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (!$Stopped) {
        throw 'Vet med API did not stop in 30 seconds. The backup path is saved, but the API was not restarted.'
    }
}
Start-ScheduledTask -TaskName 'VetMed API'
Start-Sleep -Seconds 4
$CurrentTask = Get-ScheduledTask -TaskName 'VetMed API'
if (!$CurrentTask -or $CurrentTask.State -ne 'Running') {
    throw "Vet med API did not return to Running state. Verify the folder permissions and the log under $InstallRoot\data\logs."
}

Write-Host ''
Write-Host '[READY] Local encrypted backup destination configured.' -ForegroundColor Green
Write-Host "Backup path: $BackupDirectory"
Write-Host 'Vet med API restarted. Refresh Backup & Recovery inside the desktop app and confirm that the destination is available and writable.'
Write-Host 'Connect this drive before creating backups. If it is unplugged, backup creation will be disabled rather than falling back to the Windows system drive.'
