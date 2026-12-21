# Foreground process used by Windows Task Scheduler to keep the LAN API running.
param([string]$EnvFile = 'apps/server/.env')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root 'apps\server'
. (Join-Path $PSScriptRoot 'load-server-env.ps1') -EnvFile $EnvFile
if ([string]::IsNullOrWhiteSpace($env:VETMED_ENV) -or $env:VETMED_ENV.Trim().ToLowerInvariant() -ne 'production') {
  throw 'The Windows API service requires VETMED_ENV=production. Refusing to install or start in development mode.'
}
$env:VETMED_ENV = 'production'
$Python = Join-Path $Server '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $Python -PathType Leaf)) {
  throw "Vet med Python environment is missing: $Python. Run scripts/install-api-task.ps1 again."
}
if (!$env:VETMED_DATABASE_URL -or !$env:VETMED_DATABASE_URL.StartsWith('postgresql')) {
  throw 'Production multi-device API requires PostgreSQL. Check VETMED_DATABASE_URL in apps/server/.env.'
}
if (!$env:VETMED_DATA_DIR) { $env:VETMED_DATA_DIR = Join-Path $Server 'data' }
$LogDir = Join-Path $env:VETMED_DATA_DIR 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir ("api-{0}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Write-ApiLog {
  param([Parameter(Mandatory = $true)][string]$Message)
  [System.IO.File]::AppendAllText($LogFile, $Message + [Environment]::NewLine, $Utf8NoBom)
}

function Invoke-ApiPythonProcess {
  param(
    [Parameter(Mandatory = $true)][string]$Stage,
    [Parameter(Mandatory = $true)][string[]]$Arguments
  )

  $stdoutLog = "$LogFile.$Stage.stdout.log"
  $stderrLog = "$LogFile.$Stage.stderr.log"
  Remove-Item -LiteralPath $stdoutLog, $stderrLog -Force -ErrorAction SilentlyContinue
  Write-ApiLog "[$(Get-Date -Format o)] Starting stage '$Stage': $Python $($Arguments -join ' ')"

  try {
    $process = Start-Process -FilePath $Python -ArgumentList $Arguments -WorkingDirectory $Server -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog -WindowStyle Hidden -Wait -PassThru -ErrorAction Stop
  } catch {
    Write-ApiLog "[$(Get-Date -Format o)] Could not start stage '$Stage': $($_.Exception.ToString())"
    throw
  }

  $exitCode = [int]$process.ExitCode
  Write-ApiLog "[$(Get-Date -Format o)] Stage '$Stage' exited with code $exitCode (PID $($process.Id))."
  foreach ($stream in @(
    @{ Name = 'stdout'; Path = $stdoutLog },
    @{ Name = 'stderr'; Path = $stderrLog }
  )) {
    if (Test-Path -LiteralPath $stream.Path -PathType Leaf) {
      $streamText = [System.IO.File]::ReadAllText($stream.Path)
      if (![string]::IsNullOrWhiteSpace($streamText)) {
        Write-ApiLog "--- $Stage $($stream.Name) ---"
        [System.IO.File]::AppendAllText($LogFile, $streamText.TrimEnd() + [Environment]::NewLine, $Utf8NoBom)
      }
    }
  }
  return $exitCode
}

# Remove all per-stage stdout/stderr files and master logs together after 30 days.
Get-ChildItem $LogDir -Filter 'api-*' -File -ErrorAction SilentlyContinue |
  Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } |
  Remove-Item -Force -ErrorAction SilentlyContinue

[System.IO.File]::WriteAllText($LogFile, "[$(Get-Date -Format o)] Starting Vet med API service", $Utf8NoBom)
Set-Location $Server

# The Windows startup trigger may run before PostgreSQL is ready. Run all
# Python stages as child processes with separate stdout/stderr files. This
# avoids PowerShell 5.1 native-stream redirection and mixed-encoding log files.
$dbExit = Invoke-ApiPythonProcess -Stage 'preflight-db' -Arguments @(
  '-m', 'app.service_preflight', 'wait-for-db', '--interval-seconds', '5'
)
if ($dbExit -ne 0) { throw "PostgreSQL preflight failed with exit code $dbExit. Inspect $LogFile" }

$schemaExit = Invoke-ApiPythonProcess -Stage 'preflight-schema' -Arguments @(
  '-m', 'app.service_preflight', 'verify-schema'
)
if ($schemaExit -ne 0) { throw "Database schema preflight failed with exit code $schemaExit. Inspect $LogFile" }

$Cert = Join-Path $Server 'certs\vetmed-server.crt.pem'
$Key = Join-Path $Server 'certs\vetmed-server.key.pem'
$hasCert = Test-Path -LiteralPath $Cert -PathType Leaf
$hasKey = Test-Path -LiteralPath $Key -PathType Leaf
if ($hasCert -ne $hasKey) {
  throw 'The Vet med TLS certificate/key pair is incomplete. Restore both files before starting the API.'
}

$runtimeArguments = @('-m', 'app.service_preflight', 'validate-runtime')
if ($hasCert) {
  $runtimeArguments += @('--tls-cert', $Cert, '--tls-key', $Key)
}
$runtimeExit = Invoke-ApiPythonProcess -Stage 'preflight-runtime' -Arguments $runtimeArguments
if ($runtimeExit -ne 0) {
  throw "API runtime preflight failed with exit code $runtimeExit. Inspect $LogFile and the preflight-runtime stderr log."
}

$uvicornArguments = @(
  '-m', 'uvicorn', 'app.main:app',
  '--port', '8765',
  '--log-level', 'info'
)
if ($hasCert) {
  $uvicornArguments += @(
    '--host', '0.0.0.0',
    '--ssl-certfile', $Cert,
    '--ssl-keyfile', $Key
  )
  Write-ApiLog "[$(Get-Date -Format o)] Starting LAN HTTPS listener on 0.0.0.0:8765."
} else {
  $uvicornArguments += @('--host', '127.0.0.1')
  Write-ApiLog "[$(Get-Date -Format o)] TLS pair absent; starting loopback-only API on 127.0.0.1:8765."
}

$uvicornExit = Invoke-ApiPythonProcess -Stage 'uvicorn' -Arguments $uvicornArguments
Write-ApiLog "[$(Get-Date -Format o)] Uvicorn stopped with exit code $uvicornExit."
if ($uvicornExit -ne 0) {
  throw "Uvicorn exited with code $uvicornExit. Inspect $LogFile and the uvicorn stderr log."
}
exit 0
