[CmdletBinding()]
param(
    [string]$EnvFile = 'apps/server/.env',
    [switch]$SkipDockerPostgres
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
$EnvPath = Join-Path $Root $EnvFile
$ComposeFile = Join-Path $Root 'docker-compose.yml'
$InstallTaskScript = Join-Path $PSScriptRoot 'install-api-task.ps1'

function Require-Command([string]$Name, [string]$Hint) {
    if (!(Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "$Name is required. $Hint"
    }
}

function Test-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if ($env:OS -ne 'Windows_NT') {
    throw 'The Local server installer must run on Windows 10/11.'
}
if (!(Test-Administrator)) {
    throw 'Open PowerShell with Run as administrator, then run scripts/install-local-server.ps1 again.'
}
if (!(Test-Path $EnvPath)) {
    throw "Missing $EnvPath. Copy .env.example to apps/server/.env and replace every placeholder before continuing."
}
if (!(Test-Path $ComposeFile)) {
    throw "Docker Compose file not found: $ComposeFile"
}

. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
if (!$env:VETMED_DATABASE_URL -or !$env:VETMED_DATABASE_URL.StartsWith('postgresql')) {
    throw 'VETMED_DATABASE_URL must point to PostgreSQL. SQLite is not supported for multi-PC clinic operation.'
}
if ($env:VETMED_DATABASE_URL -match 'REPLACE_WITH|CHANGE_ME|YOUR_PASSWORD') {
    throw 'VETMED_DATABASE_URL still contains a placeholder. Set a real PostgreSQL password in the local .env file.'
}
Require-Command 'py' 'Install Python 3.12+ and enable the Windows py launcher.'
$pythonVersionText = (& py -3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')").Trim()
if ($LASTEXITCODE -ne 0 -or [version]$pythonVersionText -lt [version]'3.12') {
    throw "Vet med requires Python 3.12 or newer. Detected: $pythonVersionText"
}
if ($env:VETMED_ENV -ne 'production') {
    throw 'Set VETMED_ENV=production in apps/server/.env before installing the multi-PC Local server.'
}
$storageBackend = if ($env:VETMED_STORAGE_BACKEND) { $env:VETMED_STORAGE_BACKEND.Trim().ToLowerInvariant() } else { 'local' }
if ($storageBackend -ne 'local') {
    throw 'This installer prepares Local mode only. Set VETMED_STORAGE_BACKEND=local; Cloud deployment is configured separately.'
}

try {
    $databaseUri = [uri]($env:VETMED_DATABASE_URL -replace '^postgresql\+psycopg://', 'postgresql://')
} catch {
    throw 'VETMED_DATABASE_URL is not a valid PostgreSQL connection URL.'
}
$databaseHost = $databaseUri.DnsSafeHost
$databasePort = if ($databaseUri.IsDefaultPort -or $databaseUri.Port -lt 1) { 5432 } else { $databaseUri.Port }

if (!$SkipDockerPostgres) {
    if (!$env:POSTGRES_PASSWORD -or $env:POSTGRES_PASSWORD -match 'REPLACE_WITH|CHANGE_ME|YOUR_PASSWORD') {
        throw 'POSTGRES_PASSWORD is missing or still a placeholder in the local .env file.'
    }
    $databaseUser = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { 'vetmed' }
    $databaseName = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { 'vetmed' }
    $credentialParts = $databaseUri.UserInfo -split ':', 2
    if ($credentialParts.Count -ne 2) {
        throw 'VETMED_DATABASE_URL must include the PostgreSQL username and password.'
    }
    $urlUser = [uri]::UnescapeDataString($credentialParts[0])
    $urlPassword = [uri]::UnescapeDataString($credentialParts[1])
    $urlDatabase = [uri]::UnescapeDataString($databaseUri.AbsolutePath.Trim('/'))
    if ($urlUser -cne $databaseUser -or $urlPassword -cne $env:POSTGRES_PASSWORD -or $urlDatabase -cne $databaseName) {
        throw 'POSTGRES_USER, POSTGRES_PASSWORD and POSTGRES_DB must match the username, decoded password and database name in VETMED_DATABASE_URL.'
    }
    Require-Command 'docker' 'Install Docker Desktop, start it, then rerun this script. To use an already managed PostgreSQL server, pass -SkipDockerPostgres.'
    & docker compose version
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker Compose v2 is unavailable. Update Docker Desktop or use -SkipDockerPostgres with an existing PostgreSQL server.'
    }
    if ($databaseHost -notin @('127.0.0.1', 'localhost') -or $databasePort -ne 5432) {
        throw 'Docker PostgreSQL maps to 127.0.0.1:5432. Update VETMED_DATABASE_URL to use localhost/127.0.0.1 port 5432, or pass -SkipDockerPostgres for an external PostgreSQL server.'
    }

    & docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker Desktop is installed but its engine is not running. Start Docker Desktop and retry.'
    }

    Write-Host 'Starting the local PostgreSQL 17 container...' -ForegroundColor Cyan
    & docker compose --env-file $EnvPath -f $ComposeFile up -d postgres
    if ($LASTEXITCODE -ne 0) {
        throw 'PostgreSQL container could not be started. Check Docker Desktop and the POSTGRES_PASSWORD entry in the local .env file.'
    }

    $databaseReady = $false
    for ($attempt = 1; $attempt -le 60; $attempt++) {
        & docker compose --env-file $EnvPath -f $ComposeFile exec -T postgres pg_isready -U $databaseUser -d $databaseName *> $null
        if ($LASTEXITCODE -eq 0) {
            $databaseReady = $true
            break
        }
        Start-Sleep -Seconds 5
    }
    if (!$databaseReady) {
        throw 'PostgreSQL did not become ready within five minutes. The container and its data were left in place; inspect Docker Desktop logs before retrying.'
    }
} else {
    Write-Host ('Waiting for PostgreSQL at ' + $databaseHost + ':' + $databasePort + '...') -ForegroundColor Cyan
    $databaseReady = $false
    for ($attempt = 1; $attempt -le 60; $attempt++) {
        $tcp = [System.Net.Sockets.TcpClient]::new()
        try {
            $pending = $tcp.BeginConnect($databaseHost, $databasePort, $null, $null)
            if ($pending.AsyncWaitHandle.WaitOne(3000)) {
                $tcp.EndConnect($pending)
                $databaseReady = $true
                break
            }
        } catch {
            # The server may still be starting; retry without changing its data.
        } finally {
            $tcp.Dispose()
        }
        Start-Sleep -Seconds 5
    }
    if (!$databaseReady) {
        throw 'The configured PostgreSQL host did not accept TCP connections within five minutes. No database migrations were run.'
    }
}

Write-Host 'Registering the Vet med API as a Windows startup task...' -ForegroundColor Cyan
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $InstallTaskScript -EnvFile $EnvFile
if ($LASTEXITCODE -ne 0) {
    throw 'API service setup did not complete. Review the error above; the database container and clinic data were not deleted.'
}

$task = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
if (!$task) {
    throw 'The VetMed API scheduled task was not found after installation.'
}

Write-Host ''
Write-Host 'Vet med Local server setup has been submitted.' -ForegroundColor Green
Write-Host "Scheduled task state: $($task.State)"
Write-Host 'The API task waits for PostgreSQL, applies Alembic migrations, and then starts the API.'
Write-Host 'Check readiness on the server: http://127.0.0.1:8765/health/ready (before TLS is configured).'
Write-Host "First-admin bootstrap token: $(Join-Path $Server 'data\bootstrap.token')"
Write-Host ''
Write-Host 'Network access has NOT been opened. To enable LAN HTTPS later:'
Write-Host '1. Create a clinic CA/server certificate with scripts/create-lan-certificate.ps1.'
Write-Host '2. Trust only the public CA certificate on each client PC.'
Write-Host '3. Restart the VetMed API task after the certificate is installed.'
Write-Host '4. Run scripts/allow-lan-api.ps1 from an elevated PowerShell window.'
Write-Host 'Do not copy the CA private key to client devices or expose PostgreSQL port 5432 to the LAN.'
Write-Host ''
Write-Host 'This script does not create the first administrator, install the desktop client, or deploy Cloud/Hybrid services.'
