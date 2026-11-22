# Run elevated on the clinic server PC. This removes only the scheduled task; it does not delete clinic data.
$ErrorActionPreference = 'Stop'
Stop-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName 'VetMed API' -Confirm:$false -ErrorAction SilentlyContinue
Write-Host 'Vet med API scheduled task removed. Clinic database and files were not deleted.' -ForegroundColor Yellow
