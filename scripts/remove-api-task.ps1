#requires -RunAsAdministrator
# Remove only the Vet med API scheduled task. Clinic database and files are preserved.
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
if (!$task) {
    Write-Host 'Vet med API scheduled task is already absent. Clinic database and files were not changed.' -ForegroundColor Yellow
    exit 0
}

if ($task.State -in @('Running', 'Queued')) {
    Stop-ScheduledTask -TaskName 'VetMed API'
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    $stopped = $false
    do {
        $current = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
        if (!$current -or $current.State -notin @('Running', 'Queued')) {
            $stopped = $true
            break
        }
        Start-Sleep -Seconds 1
    } while ([DateTime]::UtcNow -lt $deadline)
    if (!$stopped) {
        throw 'Vet med API task did not stop within 30 seconds. The task was not unregistered.'
    }
}

# Task Scheduler may report Ready after its PowerShell parent exits while a
# child Uvicorn process survives. Do not unregister the task until the port is free.
$listeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count -gt 0) {
    $owners = ($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
    throw "A process still listens on Vet med API port 8765 (PID: $owners). The task was not unregistered; stop the remaining process deliberately and retry."
}

Unregister-ScheduledTask -TaskName 'VetMed API' -Confirm:$false -ErrorAction Stop
if (Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue) {
    throw 'Windows did not confirm removal of the Vet med API scheduled task.'
}
Write-Host 'Vet med API scheduled task removed. Clinic database, backups and files were not deleted.' -ForegroundColor Yellow
