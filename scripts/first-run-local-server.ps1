#requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PackageRoot,
    [string]$PostgresInstallRoot = (Join-Path $env:ProgramFiles 'VetMedPostgreSQL17'),
    [string]$PostgresInstallerPath = '',
    [switch]$ShowBootstrapToken
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:OS -ne 'Windows_NT') {
    throw 'Automatic Vet med server setup is supported on Windows 10/11 x64 only.'
}

$PackageRoot = (Resolve-Path -LiteralPath $PackageRoot).Path
$InstallRoot = Join-Path $env:ProgramData 'VetMed'
$ServerRoot = Join-Path $InstallRoot 'apps\server'
$ScriptsRoot = Join-Path $InstallRoot 'scripts'
$DataRoot = Join-Path $InstallRoot 'data'
$SecretsRoot = Join-Path $InstallRoot 'secrets'
$EnvironmentFile = Join-Path $ServerRoot '.env'
$PostgresServiceName = 'VetMedPostgreSQL17'
$PostgresPort = 55432
$PostgresPrefix = [IO.Path]::GetFullPath($PostgresInstallRoot).TrimEnd('\')
$PostgresDataDirectory = Join-Path $PostgresPrefix 'data'
$PostgresBin = Join-Path $PostgresPrefix 'bin'
$DefaultPostgresPrefix = [IO.Path]::GetFullPath((Join-Path $env:ProgramFiles 'PostgreSQL\17')).TrimEnd('\')
if (![string]::IsNullOrWhiteSpace($PostgresInstallerPath)) {
    $PostgresInstallerPath = (Resolve-Path -LiteralPath $PostgresInstallerPath -ErrorAction Stop).Path
    if ($PostgresPrefix -ieq $DefaultPostgresPrefix) {
        throw 'The isolated installer path must use a separate PostgreSQL installation directory; the image PostgreSQL directory is protected.'
    }
    if (Test-Path -LiteralPath $PostgresPrefix) {
        throw "The isolated PostgreSQL installation directory already exists. Refusing to reuse or overwrite it: $PostgresPrefix"
    }
    $installerSignature = Get-AuthenticodeSignature -FilePath $PostgresInstallerPath
    if ($installerSignature.Status -ne 'Valid') {
        throw "The PostgreSQL installer signature is not valid: $($installerSignature.Status)"
    }
}
$Psql = Join-Path $PostgresBin 'psql.exe'
$CreatedAt = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'

function New-Secret {
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        do {
            # Base64 from 49 random bytes always contains a non-alphanumeric
            # "=" suffix; enforce uppercase, lowercase and digits for Windows
            # local-account password complexity as well.
            $bytes = New-Object byte[] 49
            $rng.GetBytes($bytes)
            $candidate = [Convert]::ToBase64String($bytes)
        } while (
            $candidate -cnotmatch '[A-Z]' -or
            $candidate -cnotmatch '[a-z]' -or
            $candidate -cnotmatch '[0-9]' -or
            $candidate -notmatch '[^A-Za-z0-9]'
        )
    }
    finally {
        $rng.Dispose()
    }
    return $candidate
}

function Refresh-ProcessPath {
    $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = (@($machinePath, $userPath, $env:Path) | Where-Object { $_ }) -join ';'
}

function Install-PythonRuntime {
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        & $launcher.Source -3.14 -c 'import sys; raise SystemExit(0 if (3,14,11) <= sys.version_info[:3] < (3,15) else 1)' *> $null
        if ($LASTEXITCODE -eq 0) { return }
    }

    # Install from the official python.org x64 installer. Its SHA-256 and
    # Authenticode publisher are verified before the installer is executed.
    # This avoids relying on optional Windows package-management components.
    $pythonDownloader = Join-Path $ScriptsRoot 'download-python314-installer.ps1'
    if (!(Test-Path -LiteralPath $pythonDownloader -PathType Leaf)) {
        throw 'The official Python 3.14 downloader is missing from the installed Vet med server package.'
    }

    $pythonInstallerTemp = Join-Path $DataRoot ('python-installer-' + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Force -Path $pythonInstallerTemp
    Set-RestrictedAcl -Path $pythonInstallerTemp -Directory
    try {
        Write-Host '[Vet med] Downloading the verified Python 3.14 runtime from python.org...' -ForegroundColor Cyan
        $pythonDownload = @(& $pythonDownloader -DownloadDirectory $pythonInstallerTemp)
        if ($pythonDownload.Count -ne 1 -or [string]::IsNullOrWhiteSpace([string]$pythonDownload[0])) {
            throw 'The Python 3.14 downloader did not return exactly one verified installer path.'
        }
        $pythonInstallerPath = (Resolve-Path -LiteralPath ([string]$pythonDownload[0]) -ErrorAction Stop).Path

        Write-Host '[Vet med] Installing Python 3.14 runtime...' -ForegroundColor Cyan
        $pythonInstallLog = Join-Path $pythonInstallerTemp 'python-install.log'
        $pythonArguments = @(
            '/quiet', '/norestart', '/log', ('"' + $pythonInstallLog + '"'),
            'InstallAllUsers=1', 'PrependPath=1', 'Include_launcher=1',
            'InstallLauncherAllUsers=1', 'Include_pip=1', 'Include_test=0',
            'Include_doc=0', 'Shortcuts=0'
        )
        $pythonProcess = Start-Process -FilePath $pythonInstallerPath -ArgumentList $pythonArguments -Wait -PassThru
        # 0 = success; 3010 = success with a restart pending.
        if ($pythonProcess.ExitCode -ne 0 -and $pythonProcess.ExitCode -ne 3010) {
            $pythonLogTail = ''
            if (Test-Path -LiteralPath $pythonInstallLog -PathType Leaf) {
                $pythonLogTail = (Get-Content -LiteralPath $pythonInstallLog -Tail 20 -ErrorAction SilentlyContinue) -join ' | '
            }
            throw "Python 3.14 could not be installed (installer exit code $($pythonProcess.ExitCode)). Log: $pythonInstallLog $pythonLogTail"
        }

        Refresh-ProcessPath
        $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
        if (!$launcher) {
            throw 'Python setup finished but the Windows py launcher was not found. Restart Windows and rerun Vet med setup.'
        }
        & $launcher.Source -3.14 -c 'import sys; print(sys.version)'
        if ($LASTEXITCODE -ne 0) {
            throw 'Python 3.14 could not be started after installation.'
        }
    }
    finally {
        # Do not leave the installer executable or its logs in the clinic data directory.
        Remove-Item -LiteralPath $pythonInstallerTemp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Get-ServerIPv4 {
    # The LAN endpoint and firewall must use the same trusted Windows network profile.
    # Never pick an address from a Public, VPN or loopback NIC.
    $privateProfiles = @(Get-NetConnectionProfile -ErrorAction Stop |
        Where-Object { $_.NetworkCategory -eq 'Private' })
    if ($privateProfiles.Count -eq 0) {
        throw 'No active Private network profile was found. Set the clinic Ethernet/Wi-Fi network to Private in Windows Settings, then retry. Vet med will not open its LAN firewall rule on a Public network.'
    }

    $candidates = @()
    foreach ($profile in $privateProfiles) {
        $adapter = Get-NetAdapter -InterfaceIndex $profile.InterfaceIndex -ErrorAction SilentlyContinue |
            Where-Object { $_.Status -eq 'Up' } |
            Select-Object -First 1
        if (!$adapter) { continue }

        $configuration = Get-NetIPConfiguration -InterfaceIndex $profile.InterfaceIndex -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if (!$configuration) { continue }

        $interface = Get-NetIPInterface -InterfaceIndex $profile.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Select-Object -First 1
        $metric = if ($interface) { [int]$interface.InterfaceMetric } else { 9999 }
        $hasGateway = [bool]$configuration.IPv4DefaultGateway

        foreach ($address in @($configuration.IPv4Address)) {
            $ip = [string]$address.IPAddress
            if ([string]::IsNullOrWhiteSpace($ip) -or $ip -like '127.*' -or $ip -like '169.254.*') { continue }
            $candidates += [pscustomobject]@{
                IPAddress = $ip
                InterfaceAlias = [string]$adapter.Name
                InterfaceIndex = [int]$profile.InterfaceIndex
                HardwareInterface = [bool]$adapter.HardwareInterface
                HasGateway = $hasGateway
                InterfaceMetric = $metric
            }
        }
    }

    if ($candidates.Count -eq 0) {
        throw 'No active IPv4 address was found on a connected Private network adapter. Connect the clinic PC to its Private Ethernet/Wi-Fi network and retry.'
    }

    # Prefer a physical NIC with a gateway, then the lowest Windows interface metric.
    # Virtual adapters remain a fallback for supported VM deployments.
    $selected = $candidates | Sort-Object @{ Expression = { if ($_.HardwareInterface) { 0 } else { 1 } } }, @{ Expression = { if ($_.HasGateway) { 0 } else { 1 } } }, @{ Expression = { $_.InterfaceMetric } } | Select-Object -First 1
    if ($candidates.Count -gt 1) {
        Write-Warning "Multiple Private IPv4 interfaces were found. Vet med selected $($selected.InterfaceAlias) ($($selected.IPAddress)); verify this is the clinic LAN adapter and reserve this address in the router."
    } else {
        Write-Host "Vet med clinic LAN interface: $($selected.InterfaceAlias) ($($selected.IPAddress)). Reserve this address in the router to keep employee PCs connected." -ForegroundColor Cyan
    }
    $script:VetMedServerInterfaceAlias = $selected.InterfaceAlias
    return $selected.IPAddress
}

function Set-RestrictedAcl([string]$Path, [switch]$Directory) {
    # Keep access for the exact elevated setup identity as well as SYSTEM and
    # Administrators. UAC/service-runner tokens are not always resolved through
    # the broad Administrators group in every child process.
    $setupIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    try {
        $setupSid = $setupIdentity.User.Value
    }
    finally {
        $setupIdentity.Dispose()
    }

    if ($Directory) {
        & icacls.exe $Path /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "*${setupSid}:(OI)(CI)F" /T /C | Out-Null
    } else {
        & icacls.exe $Path /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' "*${setupSid}:F" | Out-Null
    }
    if ($LASTEXITCODE -ne 0) { throw "Could not secure permissions for $Path." }
}

function Invoke-Psql([string[]]$Arguments) {
    & $Psql @Arguments
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL command failed (exit code $LASTEXITCODE)." }
}

Write-Host '[Vet med] Preparing the local clinic server...' -ForegroundColor Cyan
$requiredSource = @(
    (Join-Path $PackageRoot 'apps\server\app'),
    (Join-Path $PackageRoot 'apps\server\migrations'),
    (Join-Path $PackageRoot 'apps\server\alembic.ini'),
    (Join-Path $PackageRoot 'apps\server\requirements.txt'),
    (Join-Path $PackageRoot 'scripts\install-api-task.ps1'),
    (Join-Path $PackageRoot 'scripts\load-server-env.ps1'),
    (Join-Path $PackageRoot 'scripts\run-api-service.ps1'),
    (Join-Path $PackageRoot 'scripts\restore-backup.ps1'),
    (Join-Path $PackageRoot 'scripts\set-backup-destination.ps1'),
    (Join-Path $PackageRoot 'scripts\renew-lan-server-certificate.ps1'),
    (Join-Path $PackageRoot 'scripts\assert-postgres17-install-safe.ps1'),
    (Join-Path $PackageRoot 'scripts\download-postgres17-installer.ps1'),
    (Join-Path $PackageRoot 'scripts\download-python314-installer.ps1'),
    (Join-Path $PackageRoot 'scripts\show-bootstrap-token.ps1')
)
foreach ($path in $requiredSource) {
    if (!(Test-Path -LiteralPath $path)) { throw "The installer is missing a required server component: $path" }
}

New-Item -ItemType Directory -Force -Path $InstallRoot, $SecretsRoot, $DataRoot | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $InstallRoot 'apps') | Out-Null
New-Item -ItemType Directory -Force -Path $ServerRoot, $ScriptsRoot | Out-Null
$SetupLog = Join-Path $InstallRoot 'setup.log'
trap {
    $Failure = $_
    try {
        Write-Host "[FAILED] $Failure" -ForegroundColor Red
        Stop-Transcript | Out-Null
    } catch { }
    # After closing the transcript, restamp its DACL so the same elevated setup
    # identity can retrieve the original failure from the acceptance harness.
    try {
        if (Test-Path -LiteralPath $SetupLog -PathType Leaf) {
            Set-RestrictedAcl -Path $SetupLog
        }
    } catch {
        Write-Warning "Could not reapply the protected setup-log ACL: $($_.Exception.Message)"
    }
    exit 1
}
try {
    Start-Transcript -Path $SetupLog -Append -Force | Out-Null
}
catch {
    throw "Could not open the protected setup log at ${SetupLog}: $($_.Exception.Message)"
}

# Fail fast before stopping services, copying files, downloading PostgreSQL,
# or installing Python packages. A public/untrusted network must never trigger
# a half-installed clinic host.
$serverIp = Get-ServerIPv4

# Stop the existing API before replacing runtime files or resetting ACLs.
$ExistingApiTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
if ($ExistingApiTask -and $ExistingApiTask.State -in @('Running', 'Queued')) {
    Write-Host '[Vet med] Stopping the API before updating server files...' -ForegroundColor Cyan
    Stop-ScheduledTask -TaskName 'VetMed API'
    $ApiStopped = $false
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        $CurrentApiTask = Get-ScheduledTask -TaskName 'VetMed API' -ErrorAction SilentlyContinue
        if (!$CurrentApiTask -or $CurrentApiTask.State -notin @('Running', 'Queued')) {
            $ApiStopped = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (!$ApiStopped) {
        throw 'The existing VetMed API did not stop within 30 seconds. Server files were not replaced.'
    }
}

# A task can report Ready after its PowerShell parent exits while a child
# Uvicorn process remains alive. Never replace files or ACLs while TCP/8765
# still has a listener.
$remainingApiListeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
if ($remainingApiListeners.Count -gt 0) {
    $listenerOwners = ($remainingApiListeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
    throw "A process still listens on Vet med API port 8765 (PID: $listenerOwners). Server files and ACLs were not changed."
}

# Do not change ProgramData ACLs while the API is still running. The service
# is now stopped, so it is safe to reapply the locked-down installation ACLs.
Set-RestrictedAcl -Path $InstallRoot -Directory

Copy-Item -Path (Join-Path $PackageRoot 'apps\server\*') -Destination $ServerRoot -Recurse -Force
Copy-Item -Path (Join-Path $PackageRoot 'scripts\*') -Destination $ScriptsRoot -Recurse -Force
Set-RestrictedAcl -Path $SecretsRoot -Directory

# Install only the dedicated Vet med PostgreSQL service. Never modify another
# PostgreSQL instance or reuse an unknown database cluster.
$service = Get-Service -Name $PostgresServiceName -ErrorAction SilentlyContinue
$superSecretFile = Join-Path $SecretsRoot 'postgres-superuser.secret'
$serviceSecretFile = Join-Path $SecretsRoot 'postgres-service.secret'
$appSecretFile = Join-Path $SecretsRoot 'database-app.secret' # Protected migration/owner credential; not used by the API runtime.
$runtimeSecretFile = Join-Path $SecretsRoot 'database-runtime.secret'
$migrationUrlSecretFile = Join-Path $SecretsRoot 'database-migration-url.secret'
if (!$service) {
    # The EDB installer may treat a same-major existing installation as an upgrade
    # and ignore the requested isolated prefix. Refuse before invoking it.
    $postgresSafetyCheck = Join-Path $PackageRoot 'scripts\assert-postgres17-install-safe.ps1'
    if (!(Test-Path -LiteralPath $postgresSafetyCheck -PathType Leaf)) {
        throw 'The PostgreSQL 17 installation safety check is missing from the server package.'
    }
    & $postgresSafetyCheck -ManagedServiceName $PostgresServiceName -PostgresInstallRoot $PostgresPrefix

    $postgresInstallerTemp = Join-Path $DataRoot ('postgres-installer-' + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Force -Path $postgresInstallerTemp
    Set-RestrictedAcl -Path $postgresInstallerTemp -Directory
    if ([string]::IsNullOrWhiteSpace($PostgresInstallerPath)) {
        $postgresDownloader = Join-Path $ScriptsRoot 'download-postgres17-installer.ps1'
        if (!(Test-Path -LiteralPath $postgresDownloader -PathType Leaf)) {
            throw 'The official PostgreSQL 17 downloader is missing from the installed Vet med server package.'
        }
        Write-Host '[Vet med] Downloading the verified PostgreSQL 17 runtime from EDB...' -ForegroundColor Cyan
        $downloadResult = @(& $postgresDownloader -DownloadDirectory $postgresInstallerTemp)
        if ($downloadResult.Count -ne 1 -or [string]::IsNullOrWhiteSpace([string]$downloadResult[0])) {
            throw 'The PostgreSQL 17 downloader did not return exactly one verified installer path.'
        }
        $PostgresInstallerPath = [string]$downloadResult[0]
    }
    $PostgresInstallerPath = (Resolve-Path -LiteralPath $PostgresInstallerPath -ErrorAction Stop).Path
    $installerSignature = Get-AuthenticodeSignature -FilePath $PostgresInstallerPath
    if ($installerSignature.Status -ne 'Valid') {
        throw "The PostgreSQL installer signature is not valid: $($installerSignature.Status)"
    }
    if (!$installerSignature.SignerCertificate -or $installerSignature.SignerCertificate.Subject -notmatch '(?i)CN=EnterpriseDB Corporation') {
        $signerSubject = if ($installerSignature.SignerCertificate) { $installerSignature.SignerCertificate.Subject } else { '<missing signer certificate>' }
        throw "The PostgreSQL installer is not signed by the expected EnterpriseDB Corporation publisher: $signerSubject"
    }

    $occupied = New-Object System.Net.Sockets.TcpClient
    try {
        $connect = $occupied.BeginConnect('127.0.0.1', $PostgresPort, $null, $null)
        if ($connect.AsyncWaitHandle.WaitOne(1500) -and $occupied.Connected) {
            throw "Port $PostgresPort is already in use by another service. Vet med did not change it."
        }
    } finally { $occupied.Dispose() }

    if (Test-Path -LiteralPath $PostgresPrefix) {
        throw "A PostgreSQL installation directory exists without the Vet med managed service. Refusing to adopt or overwrite it: $PostgresPrefix"
    }
    if (!(Test-Path $superSecretFile)) {
        [IO.File]::WriteAllText($superSecretFile, (New-Secret), [Text.Encoding]::ASCII)
        Set-RestrictedAcl -Path $superSecretFile
    }
    if (!(Test-Path $serviceSecretFile)) {
        [IO.File]::WriteAllText($serviceSecretFile, (New-Secret), [Text.Encoding]::ASCII)
        Set-RestrictedAcl -Path $serviceSecretFile
    }
    $pgSuperPassword = (Get-Content -LiteralPath $superSecretFile -Raw).Trim()
    $pgServicePassword = (Get-Content -LiteralPath $serviceSecretFile -Raw).Trim()
    if (!$pgServicePassword) { throw 'The protected PostgreSQL service-account credential is empty.' }
    # Keep installer credentials out of the EDB installer process command line.
    # The EDB option file is stored under ProgramData with SYSTEM/Admin-only ACLs
    # and is removed immediately after the installer exits.
    $postgresOptionFile = Join-Path $SecretsRoot 'postgres-install-options.ini'
    $optionLines = @(
        'mode=unattended',
        'unattendedmodeui=none',
        'superaccount=postgres',
        "superpassword=$pgSuperPassword",
        "servicepassword=$pgServicePassword",
        "servicename=$PostgresServiceName",
        'serviceaccount=VetMedPostgres',
        'enable_acledit=1',
        "serverport=$PostgresPort",
        "prefix=$PostgresPrefix",
        "datadir=$PostgresDataDirectory",
        'enable-components=server,commandlinetools',
        'disable-components=pgAdmin,stackbuilder'
    )
    [IO.File]::WriteAllLines($postgresOptionFile, $optionLines, [Text.Encoding]::ASCII)
    Set-RestrictedAcl -Path $postgresOptionFile
    Write-Host '[Vet med] Installing the dedicated PostgreSQL 17 service...' -ForegroundColor Cyan
    # EDB may write install logs into TEMP. Give this installation its own
    # protected temporary directory so no image-provided PostgreSQL files or
    # logs are reused or removed.
    $postgresDebugTrace = Join-Path $postgresInstallerTemp 'postgresql-installer-debug.log'
    $installerStdout = Join-Path $postgresInstallerTemp 'installer-stdout.log'
    $installerStderr = Join-Path $postgresInstallerTemp 'installer-stderr.log'
    $previousTemp = $env:TEMP
    $previousTmp = $env:TMP
    $env:TEMP = $postgresInstallerTemp
    $env:TMP = $postgresInstallerTemp
    try {
        Write-Host '[Vet med] Installing the isolated PostgreSQL 17 instance from the checksum- and signature-verified EDB installer...' -ForegroundColor Cyan
        # Explicit unattended flags make the intended execution mode clear.
        # Passwords remain in the ACL-protected option file, never in argv.
        # EDB's debug trace and redirected streams are retained on failure.
        $installerArguments = '--mode unattended --unattendedmodeui none --debuglevel 4 --optionfile "' +
            $postgresOptionFile + '" --debugtrace "' + $postgresDebugTrace + '"'
        $installerStartedAt = Get-Date
        $installerProcess = Start-Process -FilePath $PostgresInstallerPath -ArgumentList $installerArguments -WorkingDirectory $postgresInstallerTemp -Wait -PassThru -RedirectStandardOutput $installerStdout -RedirectStandardError $installerStderr
        $installerExitCode = $installerProcess.ExitCode
        $installerDuration = (Get-Date) - $installerStartedAt
        Write-Host "[Vet med] EDB installer process exited with code $installerExitCode after $([int]$installerDuration.TotalSeconds) seconds."
        if ($installerExitCode -ne 0) {
            throw "PostgreSQL 17 isolated installer failed (exit code $installerExitCode). Diagnostics: $postgresInstallerTemp"
        }
    }
    finally {
        Remove-Item -LiteralPath $postgresOptionFile -Force -ErrorAction SilentlyContinue
        if ($null -eq $previousTemp) { Remove-Item Env:TEMP -ErrorAction SilentlyContinue } else { $env:TEMP = $previousTemp }
        if ($null -eq $previousTmp) { Remove-Item Env:TMP -ErrorAction SilentlyContinue } else { $env:TMP = $previousTmp }
    }
    Refresh-ProcessPath
    # Verify service registration rather than trusting the installer exit code.
    # Allow Windows service registration to settle after the installer exits.
    $service = $null
    for ($attempt = 1; $attempt -le 40; $attempt++) {
        $service = Get-Service -Name $PostgresServiceName -ErrorAction SilentlyContinue
        if ($service) { break }
        Start-Sleep -Seconds 3
    }
    if (!$service) {
        $relatedServices = @(Get-Service -ErrorAction SilentlyContinue | Where-Object {
            $_.Name -match '(?i)postgresql|vetmedpostgres'
        })
        $relatedServiceNames = if ($relatedServices.Count) {
            ($relatedServices | ForEach-Object { "$($_.Name)=$($_.Status)" }) -join ', '
        } else { '<none>' }
        $installedPrefixExists = Test-Path -LiteralPath $PostgresPrefix -PathType Container
        $installedPsqlExists = Test-Path -LiteralPath $Psql -PathType Leaf
        $debugTraceState = if (Test-Path -LiteralPath $postgresDebugTrace -PathType Leaf) {
            "present ($((Get-Item -LiteralPath $postgresDebugTrace).Length) bytes)"
        } else { 'not created' }
        Write-Host "[Vet med] PostgreSQL installer diagnostics retained at: $postgresInstallerTemp" -ForegroundColor Yellow
        Write-Host "[Vet med] EDB debug trace: $debugTraceState"
        Write-Host "[Vet med] Install prefix exists: $installedPrefixExists; psql exists: $installedPsqlExists"
        Write-Host "[Vet med] Related Windows services: $relatedServiceNames"
        foreach ($diagnosticPath in @($installerStdout, $installerStderr)) {
            if (Test-Path -LiteralPath $diagnosticPath -PathType Leaf) {
                Write-Host "[Vet med] Tail of $([IO.Path]::GetFileName($diagnosticPath)) (sensitive lines suppressed):"
                Get-Content -LiteralPath $diagnosticPath -Tail 40 | ForEach-Object {
                    if ($_ -match '(?i)password|secret|credential|token') {
                        Write-Host '[REDACTED diagnostic line]'
                    } else {
                        Write-Host $_
                    }
                }
            }
        }
        throw "PostgreSQL installer exited without registering the dedicated Vet med service '$PostgresServiceName'. Diagnostics are retained under the protected folder $postgresInstallerTemp. No existing PostgreSQL service or directory was adopted."
    }
    # Retain diagnostic files only when setup fails.
    Remove-Item -LiteralPath $postgresInstallerTemp -Recurse -Force -ErrorAction SilentlyContinue
} else {
    if (!(Test-Path $superSecretFile)) {
        throw 'A Vet med PostgreSQL service exists but its protected setup credential is missing. Setup stopped without changing that database.'
    }
}
if (!(Test-Path $Psql)) { throw "PostgreSQL command-line tools were not found at $Psql." }
$psqlClientVersion = (& $Psql --version).Trim()
if ($LASTEXITCODE -ne 0 -or $psqlClientVersion -notmatch '\(PostgreSQL\)\s+17\.') {
    throw "Vet med requires PostgreSQL 17 client tools. Detected: $psqlClientVersion"
}

# Never adopt a service solely because its Windows service name matches Vet med.
# Confirm that it runs the exact isolated pg_ctl/data directory and dedicated
# local service identity created by this installer.
$managedServiceDetails = Get-CimInstance -ClassName Win32_Service -Filter "Name='$PostgresServiceName'" -ErrorAction Stop
$expectedPgCtlPath = [IO.Path]::GetFullPath((Join-Path $PostgresBin 'pg_ctl.exe'))
$expectedDataPath = [IO.Path]::GetFullPath($PostgresDataDirectory).TrimEnd('\')
$servicePathName = [string]$managedServiceDetails.PathName
if (
    $servicePathName -notmatch [regex]::Escape($expectedPgCtlPath) -or
    $servicePathName -notmatch [regex]::Escape($expectedDataPath)
) {
    throw "The existing '$PostgresServiceName' service does not point to the Vet med isolated PostgreSQL installation/data directory. Refusing to adopt it. Detected service path: $servicePathName"
}
if ([string]$managedServiceDetails.StartName -notmatch '(?i)(^|\\)VetMedPostgres$') {
    throw "The existing '$PostgresServiceName' service does not run as the dedicated VetMedPostgres account. Detected account: $($managedServiceDetails.StartName)"
}
Write-Host '[PASS] Existing PostgreSQL service identity, binary and data directory match the Vet med managed instance.' -ForegroundColor Green

$pgSuperPassword = (Get-Content -LiteralPath $superSecretFile -Raw).Trim()
if (!$pgSuperPassword) { throw 'The protected PostgreSQL setup credential is empty.' }
if ($service.Status -ne 'Running') { Start-Service -Name $PostgresServiceName }
$env:PGPASSWORD = $pgSuperPassword
$pgReady = Join-Path $PostgresBin 'pg_isready.exe'
$databaseReady = $false
for ($attempt = 1; $attempt -le 60; $attempt++) {
    & $pgReady -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres *> $null
    if ($LASTEXITCODE -eq 0) { $databaseReady = $true; break }
    Start-Sleep -Seconds 3
}
if (!$databaseReady) { throw 'The PostgreSQL service did not become ready within three minutes.' }
$serverVersionText = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW server_version_num').Trim()
if ($LASTEXITCODE -ne 0 -or !$serverVersionText -or [int]$serverVersionText -lt 170000 -or [int]$serverVersionText -ge 180000) {
    throw "Vet med requires a PostgreSQL 17 server. Detected server_version_num: $serverVersionText"
}
$serverDataDirectoryText = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW data_directory').Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($serverDataDirectoryText)) {
    throw 'Could not read the PostgreSQL data_directory. Refusing to modify a database whose storage location is not verified.'
}
$expectedDataPath = [IO.Path]::GetFullPath($PostgresDataDirectory).TrimEnd('\')
$actualDataPath = [IO.Path]::GetFullPath($serverDataDirectoryText).TrimEnd('\')
if ($actualDataPath -ine $expectedDataPath) {
    throw "The PostgreSQL server at port $PostgresPort uses data directory '$actualDataPath', not the Vet med managed directory '$expectedDataPath'. Refusing to alter it."
}
$serverPortText = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW port').Trim()
if ($LASTEXITCODE -ne 0 -or $serverPortText -cne "$PostgresPort") {
    throw "The PostgreSQL cluster is configured for port '$serverPortText', not Vet med's dedicated port $PostgresPort."
}

# PostgreSQL is a server-side dependency, not a LAN service. Explicitly bind it
# to IPv4 loopback even if an EDB installer or a later config edit changed the
# upstream listen_addresses default.
$listenAddresses = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW listen_addresses').Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($listenAddresses)) {
    throw 'Could not inspect PostgreSQL listen_addresses. Refusing to continue with an unverified database network binding.'
}
if ($listenAddresses -cne '127.0.0.1') {
    Invoke-Psql -Arguments @('-h','127.0.0.1','-p',"$PostgresPort",'-U','postgres','-d','postgres','-v','ON_ERROR_STOP=1','-c',"ALTER SYSTEM SET listen_addresses = '127.0.0.1'")
    Restart-Service -Name $PostgresServiceName -ErrorAction Stop
    $databaseReady = $false
    for ($attempt = 1; $attempt -le 60; $attempt++) {
        & $pgReady -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres *> $null
        if ($LASTEXITCODE -eq 0) { $databaseReady = $true; break }
        Start-Sleep -Seconds 2
    }
    if (!$databaseReady) {
        throw 'PostgreSQL did not restart after enforcing its loopback-only listener.'
    }
    $listenAddresses = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW listen_addresses').Trim()
    if ($LASTEXITCODE -ne 0 -or $listenAddresses -cne '127.0.0.1') {
        throw "PostgreSQL listen_addresses is not loopback-only after restart (found '$listenAddresses')."
    }
}
Write-Host '[PASS] PostgreSQL is restricted to 127.0.0.1; LAN clients must use the HTTPS API.' -ForegroundColor Green

if (!(Test-Path $appSecretFile)) {
    [IO.File]::WriteAllText($appSecretFile, (New-Secret), [Text.Encoding]::ASCII)
    Set-RestrictedAcl -Path $appSecretFile
}
if (!(Test-Path $runtimeSecretFile)) {
    [IO.File]::WriteAllText($runtimeSecretFile, (New-Secret), [Text.Encoding]::ASCII)
    Set-RestrictedAcl -Path $runtimeSecretFile
}
$migrationPassword = (Get-Content -LiteralPath $appSecretFile -Raw).Trim()
$runtimePassword = (Get-Content -LiteralPath $runtimeSecretFile -Raw).Trim()
if (!$migrationPassword) { throw 'The protected migration database credential is empty.' }
if (!$runtimePassword) { throw 'The protected runtime database credential is empty.' }
$sqlFile = Join-Path $SecretsRoot 'configure-database.sql'
$escapedMigrationPassword = $migrationPassword.Replace("'", "''")
$escapedRuntimePassword = $runtimePassword.Replace("'", "''")
$sql = @'
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vetmed') THEN
        EXECUTE 'ALTER ROLE vetmed WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD ' || quote_literal('__MIGRATION_PASSWORD__');
    ELSE
        EXECUTE 'CREATE ROLE vetmed WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD ' || quote_literal('__MIGRATION_PASSWORD__');
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vetmed_app') THEN
        EXECUTE 'ALTER ROLE vetmed_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT BYPASSRLS PASSWORD ' || quote_literal('__RUNTIME_PASSWORD__');
    ELSE
        EXECUTE 'CREATE ROLE vetmed_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT BYPASSRLS PASSWORD ' || quote_literal('__RUNTIME_PASSWORD__');
    END IF;
END
$$;
'@
$sql = $sql.Replace('__MIGRATION_PASSWORD__', $escapedMigrationPassword).Replace('__RUNTIME_PASSWORD__', $escapedRuntimePassword)
[IO.File]::WriteAllText($sqlFile, $sql, [Text.Encoding]::UTF8)
Set-RestrictedAcl -Path $sqlFile
try {
    Invoke-Psql -Arguments @('-h','127.0.0.1','-p',"$PostgresPort",'-U','postgres','-d','postgres','-v','ON_ERROR_STOP=1','-f',$sqlFile)
}
finally {
    Remove-Item -LiteralPath $sqlFile -Force -ErrorAction SilentlyContinue
}
$dbExistsOutput = @(& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'vetmed'" 2>&1)
$dbExistsExitCode = $LASTEXITCODE
if ($dbExistsExitCode -ne 0) {
    $dbExistsDetails = ($dbExistsOutput -join [Environment]::NewLine).Trim()
    throw "Could not check the Vet med database (psql exit code $dbExistsExitCode): $dbExistsDetails"
}
# A fresh PostgreSQL cluster has no vetmed database yet. An empty psql
# result is expected; join first so PowerShell 5.1 never calls Trim() on $null.
$dbExists = ($dbExistsOutput -join [Environment]::NewLine).Trim()
if ($dbExists -ne '1') {
    & (Join-Path $PostgresBin 'createdb.exe') -h 127.0.0.1 -p $PostgresPort -U postgres -O vetmed vetmed
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Vet med database.' }
}
$dbOwner = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = 'vetmed'").Trim()
if ($LASTEXITCODE -ne 0 -or $dbOwner -cne 'vetmed') {
    throw "The existing Vet med database is not owned by the dedicated vetmed role. Setup stopped without changing its ownership (detected owner: $dbOwner)."
}
$migrationDatabasePassword = [Uri]::EscapeDataString($migrationPassword)
$migrationDatabaseUrl = "postgresql+psycopg://vetmed:$migrationDatabasePassword@127.0.0.1:$PostgresPort/vetmed"
[IO.File]::WriteAllText($migrationUrlSecretFile, $migrationDatabaseUrl, [Text.Encoding]::ASCII)
Set-RestrictedAcl -Path $migrationUrlSecretFile

# Runtime gets DML privileges only. Schema ownership and all future migrations
# remain with the protected vetmed migration role.
$runtimeGrantsFile = Join-Path $SecretsRoot 'configure-runtime-grants.sql'
$runtimeGrantsSql = @'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO vetmed;
REVOKE CREATE ON SCHEMA public FROM vetmed_app;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM vetmed_app;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM vetmed_app;
REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM vetmed_app;
GRANT CONNECT ON DATABASE vetmed TO vetmed_app;
GRANT USAGE ON SCHEMA public TO vetmed_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO vetmed_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO vetmed_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vetmed IN SCHEMA public
    REVOKE ALL ON TABLES FROM vetmed_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vetmed IN SCHEMA public
    REVOKE ALL ON SEQUENCES FROM vetmed_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vetmed IN SCHEMA public
    REVOKE ALL ON FUNCTIONS FROM vetmed_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vetmed IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO vetmed_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vetmed IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO vetmed_app;
'@
[IO.File]::WriteAllText($runtimeGrantsFile, $runtimeGrantsSql, [Text.Encoding]::UTF8)
Set-RestrictedAcl -Path $runtimeGrantsFile
try {
    $env:PGPASSWORD = $pgSuperPassword
    Invoke-Psql -Arguments @('-h','127.0.0.1','-p',"$PostgresPort",'-U','postgres','-d','vetmed','-v','ON_ERROR_STOP=1','-f',$runtimeGrantsFile)
}
finally {
    Remove-Item -LiteralPath $runtimeGrantsFile -Force -ErrorAction SilentlyContinue
}

$env:PGPASSWORD = $runtimePassword
$appConnection = (& $Psql -h 127.0.0.1 -p $PostgresPort -U vetmed_app -d vetmed -v ON_ERROR_STOP=1 -tAc 'SELECT current_user').Trim()
$appConnectionExit = $LASTEXITCODE
$env:PGPASSWORD = $pgSuperPassword
if ($appConnectionExit -ne 0 -or $appConnection -cne 'vetmed_app') {
    throw 'The restricted Vet med runtime database account could not connect to its own database.'
}
$runtimeDdlExit = 0
$runtimeDdlStdout = ''
$runtimeDdlStderr = ''
$runtimeDdlProcess = $null
$env:PGPASSWORD = $runtimePassword
try {
    # Windows PowerShell 5.1 can promote expected native stderr to a terminating
    # error under ErrorActionPreference=Stop. Capture the denial through .NET.
    $runtimeDdlCommand = 'CREATE TABLE public.vetmed_runtime_ddl_must_fail (id INTEGER)'
    $runtimeDdlStartInfo = New-Object System.Diagnostics.ProcessStartInfo
    $runtimeDdlStartInfo.FileName = $Psql
    $runtimeDdlStartInfo.Arguments = "-h 127.0.0.1 -p $PostgresPort -U vetmed_app -d vetmed -v ON_ERROR_STOP=1 -c `"$runtimeDdlCommand`""
    $runtimeDdlStartInfo.UseShellExecute = $false
    $runtimeDdlStartInfo.RedirectStandardOutput = $true
    $runtimeDdlStartInfo.RedirectStandardError = $true
    $runtimeDdlStartInfo.CreateNoWindow = $true
    $runtimeDdlProcess = New-Object System.Diagnostics.Process
    $runtimeDdlProcess.StartInfo = $runtimeDdlStartInfo
    if (!$runtimeDdlProcess.Start()) {
        throw 'Could not start psql to verify the runtime DDL restriction.'
    }
    $runtimeDdlStdout = $runtimeDdlProcess.StandardOutput.ReadToEnd()
    $runtimeDdlStderr = $runtimeDdlProcess.StandardError.ReadToEnd()
    $runtimeDdlProcess.WaitForExit()
    $runtimeDdlExit = $runtimeDdlProcess.ExitCode
    $runtimeDdlOutput = @($runtimeDdlStdout, $runtimeDdlStderr)
}
finally {
    if ($runtimeDdlProcess) {
        $runtimeDdlProcess.Dispose()
    }
}
if ($runtimeDdlExit -eq 0) {
    $env:PGPASSWORD = $pgSuperPassword
    Invoke-Psql -Arguments @('-h','127.0.0.1','-p',"$PostgresPort",'-U','postgres','-d','vetmed','-c','DROP TABLE IF EXISTS public.vetmed_runtime_ddl_must_fail')
    throw 'The Vet med runtime database account unexpectedly has CREATE privileges.'
}
if (($runtimeDdlOutput -join [Environment]::NewLine) -notmatch 'permission denied for schema public') {
    throw "The runtime DDL denial was not caused by the expected schema privilege boundary: $($runtimeDdlOutput -join ' ')"
}
$env:PGPASSWORD = ''

Install-PythonRuntime
Refresh-ProcessPath
$pythonPath = (& py.exe -3.14 -c 'import sys; print(sys.executable)').Trim()
if ($LASTEXITCODE -ne 0 -or !(Test-Path $pythonPath)) { throw 'Could not locate the Python 3.14 executable.' }

$backupDirectory = $null
$systemDrive = $env:SystemDrive.TrimEnd('\')
$secondaryDrive = Get-CimInstance Win32_LogicalDisk |
    Where-Object { $_.DriveType -in @(2, 3) -and $_.DeviceID -ne $systemDrive -and $_.FileSystem -eq 'NTFS' -and $_.FreeSpace -gt 2GB } |
    Sort-Object DriveType |
    Select-Object -First 1
if ($secondaryDrive) {
    $backupDirectory = Join-Path ($secondaryDrive.DeviceID + '\') 'VetMedBackups'
    New-Item -ItemType Directory -Force -Path $backupDirectory | Out-Null
}

$databasePassword = [Uri]::EscapeDataString($runtimePassword)
# Build a Local-only service environment.
$environmentLines = @(
    'VETMED_ENV=production',
    'VETMED_CLINIC_NAME=Vet med Veterinary Clinic',
    'VETMED_SESSION_TTL_HOURS=12',
    "VETMED_DATA_DIR=$DataRoot",
    'VETMED_STORAGE_BACKEND=local',
    'VETMED_BACKUP_STORAGE_BACKEND=local',
    "VETMED_DATABASE_URL=postgresql+psycopg://vetmed_app:$databasePassword@127.0.0.1:$PostgresPort/vetmed"
)
if ($backupDirectory) { $environmentLines += "VETMED_BACKUP_DIR=$backupDirectory" }
[IO.File]::WriteAllLines($EnvironmentFile, $environmentLines, (New-Object System.Text.UTF8Encoding($false)))
Set-RestrictedAcl -Path $EnvironmentFile

$VenvDirectory = Join-Path $ServerRoot '.venv'
$VenvPython = Join-Path $VenvDirectory 'Scripts\python.exe'
$rebuildVenv = $false
if (Test-Path -LiteralPath $VenvPython -PathType Leaf) {
    # The API task was stopped before setup began. Rebuild only the disposable
    # Python environment when an older release left a different interpreter.
    # Clinic records, PostgreSQL data and uploaded files are stored elsewhere.
    $existingPythonVersion = ''
    try {
        # Avoid embedded quotes inside a PowerShell native argument: Windows
        # command-line parsing can strip them before Python receives the code.
        $existingPythonVersionOutput = @(& $VenvPython -c 'import sys; print(chr(46).join(map(str, sys.version_info[:3])))' 2>&1)
        $existingPythonExitCode = $LASTEXITCODE
        if ($existingPythonExitCode -eq 0 -and $existingPythonVersionOutput.Count -gt 0) {
            $existingPythonVersion = ($existingPythonVersionOutput -join '').Trim()
        }
    }
    catch {
        $existingPythonExitCode = 1
    }
    if (
        $existingPythonExitCode -ne 0 -or
        [string]::IsNullOrWhiteSpace($existingPythonVersion) -or
        [version]$existingPythonVersion -lt [version]'3.14.11' -or
        [version]$existingPythonVersion -ge [version]'3.15.0'
    ) {
        Write-Host "[Vet med] Rebuilding the Python environment (existing interpreter: '$existingPythonVersion'; required: 3.14.11 or newer 3.14)..." -ForegroundColor Cyan
        $rebuildVenv = $true
    }
}
if ($rebuildVenv -and (Test-Path -LiteralPath $VenvDirectory)) {
    Remove-Item -LiteralPath $VenvDirectory -Recurse -Force
    if (Test-Path -LiteralPath $VenvDirectory) {
        throw 'The previous Python environment could not be removed safely. Clinic data was not changed.'
    }
}
if (!(Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
    Write-Host '[Vet med] Creating the Python 3.14 API environment...' -ForegroundColor Cyan
    & $pythonPath -m venv $VenvDirectory
    if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        throw 'Could not create the Vet med Python 3.14 environment.'
    }
}
$venvVersionOutput = @(& $VenvPython -c 'import sys; print(chr(46).join(map(str, sys.version_info[:3])))' 2>&1)
$venvVersionExitCode = $LASTEXITCODE
$venvVersion = ''
if ($venvVersionExitCode -eq 0 -and $venvVersionOutput.Count -gt 0) {
    $venvVersion = ($venvVersionOutput -join '').Trim()
}
if ($venvVersionExitCode -ne 0 -or [string]::IsNullOrWhiteSpace($venvVersion)) {
    $versionDetails = ($venvVersionOutput -join [Environment]::NewLine).Trim()
    throw "Could not read the Vet med Python environment version (exit code $venvVersionExitCode). $versionDetails"
}
& $VenvPython -c 'import sys; raise SystemExit(0 if (3,14,11) <= sys.version_info[:3] < (3,15) else 1)' *> $null
$venvVersionExitCode = $LASTEXITCODE
if ($venvVersionExitCode -ne 0) {
    throw "The Vet med API environment must run Python 3.14.11 or newer 3.14 (detected '$venvVersion')."
}
& $VenvPython -m pip install --disable-pip-version-check --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'Could not prepare pip for the Vet med API.' }
& $VenvPython -m pip install --disable-pip-version-check -r (Join-Path $ServerRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Could not install the Vet med API dependencies.' }

$certDirectory = Join-Path $ServerRoot 'certs'
$serverCertificate = Join-Path $certDirectory 'vetmed-server.crt.pem'
$serverKey = Join-Path $certDirectory 'vetmed-server.key.pem'
$rootCertificate = Join-Path $certDirectory 'vetmed-root-ca.crt.pem'
$rootKey = Join-Path $certDirectory 'vetmed-root-ca.key.pem'
# Keep a persistent public DER copy beside the server certificate. It contains
# no private key; the CA signing key remains protected and is never shared with clients.
$rootDerCertificate = Join-Path $certDirectory 'vetmed-root-ca.cer'
$certificateFiles = @($serverCertificate, $serverKey, $rootCertificate, $rootKey)
$certificatePresent = @($certificateFiles | ForEach-Object { Test-Path -LiteralPath $_ -PathType Leaf })
if ($certificatePresent -notcontains $true) {
    Push-Location $ServerRoot
    try {
        & $VenvPython -m app.tls --output $certDirectory --dns-name vetmed.local --server-ip $serverIp
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the local HTTPS certificate.' }
    }
    finally {
        Pop-Location
    }
} elseif ($certificatePresent -contains $false) {
    throw 'The existing clinic TLS certificate set is incomplete. Setup stopped to avoid silently replacing the clinic CA and breaking trust on already-joined PCs. Restore the missing certificate/key from a protected backup or perform a deliberate CA rotation.'
}
$exportRootCertificate = @'
from pathlib import Path
import sys
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
source, destination = map(Path, sys.argv[1:3])
certificate = x509.load_pem_x509_certificate(source.read_bytes())
destination.write_bytes(certificate.public_bytes(Encoding.DER))
'@
& $VenvPython -c $exportRootCertificate $rootCertificate $rootDerCertificate
if ($LASTEXITCODE -ne 0 -or !(Test-Path $rootDerCertificate)) { throw 'Could not export the public clinic CA certificate for Windows trust.' }

$certificateSetupIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
try {
    $certificateSetupSid = $certificateSetupIdentity.User.Value
}
finally {
    $certificateSetupIdentity.Dispose()
}
# Protect the certificate directory and assign the required identities explicitly.
# Apply file ACLs individually rather than relying on inheritance for the public
# CA or private key files on a freshly created Windows directory.
$certificateSystemDirectoryAce = '*S-1-5-18:(OI)(CI)F'
$certificateAdministratorsDirectoryAce = '*S-1-5-32-544:(OI)(CI)F'
$certificateSetupDirectoryAce = "*${certificateSetupSid}:(OI)(CI)F"
$certificateDirectoryAclOutput = @(
    & icacls.exe $certDirectory /inheritance:r /grant:r `
        $certificateSystemDirectoryAce `
        $certificateAdministratorsDirectoryAce `
        $certificateSetupDirectoryAce 2>&1
)
$certificateDirectoryAclExitCode = $LASTEXITCODE
if ($certificateDirectoryAclExitCode -ne 0) {
    throw "Could not secure the local certificate directory (icacls exit $certificateDirectoryAclExitCode): $($certificateDirectoryAclOutput -join ' ')"
}

$certificateFilePaths = @(
    $serverCertificate,
    $serverKey,
    $rootCertificate,
    $rootKey,
    $rootDerCertificate
)
$certificateSystemFileAce = '*S-1-5-18:F'
$certificateAdministratorsFileAce = '*S-1-5-32-544:F'
$certificateSetupFileAce = "*${certificateSetupSid}:F"
foreach ($certificateFilePath in $certificateFilePaths) {
    if (!(Test-Path -LiteralPath $certificateFilePath -PathType Leaf)) {
        throw "A required certificate file is missing before ACL hardening: $certificateFilePath"
    }
    $certificateFileAclOutput = @(
        & icacls.exe $certificateFilePath /inheritance:r /grant:r `
            $certificateSystemFileAce `
            $certificateAdministratorsFileAce `
            $certificateSetupFileAce 2>&1
    )
    $certificateFileAclExitCode = $LASTEXITCODE
    if ($certificateFileAclExitCode -ne 0) {
        throw "Could not secure certificate file $certificateFilePath (icacls exit $certificateFileAclExitCode): $($certificateFileAclOutput -join ' ')"
    }
}

# Verify the exact setup identity can still read the public trust anchor after
# the private certificate directory ACLs have been applied.
$rootCertificateReadProbe = $null
try {
    $rootCertificateReadProbe = [IO.File]::Open(
        $rootDerCertificate,
        [IO.FileMode]::Open,
        [IO.FileAccess]::Read,
        [IO.FileShare]::Read
    )
    if ($rootCertificateReadProbe.Length -le 0) {
        throw 'The public clinic CA certificate is empty after export.'
    }
}
catch {
    throw "The setup identity '$certificateSetupSid' cannot read the public clinic CA after certificate ACL hardening: $($_.Exception.ToString())"
}
finally {
    if ($rootCertificateReadProbe) { $rootCertificateReadProbe.Dispose() }
}
# Trust the public clinic CA in the machine-wide Windows root store so the
# server process and every employee account on this PC use the same trust anchor.
# The shared module verifies CA constraints, the exact thumbprint and DER bytes.
$caCertificate = $null
try {
    $caCertificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($rootDerCertificate)
    $basicConstraints = $caCertificate.Extensions |
        Where-Object { $_.Oid.Value -eq '2.5.29.19' } |
        Select-Object -First 1
    if (!$basicConstraints -or
        -not ([System.Security.Cryptography.X509Certificates.X509BasicConstraintsExtension]$basicConstraints).CertificateAuthority) {
        throw 'The generated clinic root certificate is not marked as a CA certificate.'
    }


    Import-Module (Join-Path $PSScriptRoot 'VetMedCertificateTrust.psm1') -Force -ErrorAction Stop
    $null = Install-VetMedRootCertificate -CertificatePath $rootDerCertificate -ExpectedThumbprint $caCertificate.Thumbprint

}
catch {
    $trustError = $_.Exception.ToString()
    throw "Could not trust the local Vet med HTTPS certificate in LocalMachine\Root: $trustError"
}
finally {
    if ($caCertificate) { $caCertificate.Dispose() }
}

# The employee package contains only the public CA certificate and clinic
# endpoint metadata; neither private CA nor server keys ever leave this PC.
$joinWork = Join-Path $env:TEMP ("VetMed-Join-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $joinWork | Out-Null
try {
    Copy-Item -LiteralPath $rootDerCertificate -Destination (Join-Path $joinWork 'vetmed-root-ca.cer')
    $joinInfo = [ordered]@{
        version = 1
        hostname = 'vetmed.local'
        server_ip = $serverIp
        api_port = 8765
    }
    $joinInfoJson = $joinInfo | ConvertTo-Json -Depth 4
    [IO.File]::WriteAllText((Join-Path $joinWork 'clinic.json'), $joinInfoJson, (New-Object System.Text.UTF8Encoding($false)))

    $joinDirectory = Join-Path $env:PUBLIC 'Documents\Vet med'
    New-Item -ItemType Directory -Force -Path $joinDirectory | Out-Null
    $joinPackage = Join-Path $joinDirectory 'VetMed-Clinic-Join.zip'
    Compress-Archive -Path (Join-Path $joinWork '*') -DestinationPath $joinPackage -Force
    if (!(Test-Path $joinPackage -PathType Leaf)) { throw 'Could not create the employee PC join package.' }
    # Grant the current elevated installer identity explicitly as well as the
    # machine administrators and standard Users groups. Do not rely on group
    # membership/UAC token expansion when operating under a service runner.
    $setupIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    try {
        $setupUserSid = $setupIdentity.User.Value
    }
    finally {
        $setupIdentity.Dispose()
    }
    $systemAce = '*S-1-5-18:(OI)(CI)F'
    $administratorsAce = '*S-1-5-32-544:(OI)(CI)F'
    $usersDirectoryAce = '*S-1-5-32-545:(OI)(CI)RX'
    $currentUserDirectoryAce = "*$($setupUserSid):(OI)(CI)F"
    $directoryAclOutput = @(& icacls.exe $joinDirectory /inheritance:r /grant:r $systemAce $administratorsAce $usersDirectoryAce $currentUserDirectoryAce 2>&1)
    $directoryAclExitCode = $LASTEXITCODE
    if ($directoryAclExitCode -ne 0) {
        throw "Could not set clinic join directory permissions (icacls exit $directoryAclExitCode): $($directoryAclOutput -join ' ')"
    }

    $systemFileAce = '*S-1-5-18:F'
    $administratorsFileAce = '*S-1-5-32-544:F'
    $usersFileAce = '*S-1-5-32-545:R'
    $currentUserFileAce = "*$($setupUserSid):F"
    $fileAclOutput = @(& icacls.exe $joinPackage /inheritance:r /grant:r $systemFileAce $administratorsFileAce $usersFileAce $currentUserFileAce 2>&1)
    $fileAclExitCode = $LASTEXITCODE
    if ($fileAclExitCode -ne 0) {
        throw "Could not set explicit clinic join ZIP permissions (icacls exit $fileAclExitCode): $($fileAclOutput -join ' ')"
    }

    # Verify that the exact process identity can open the completed ZIP before
    # calculating its checksum or presenting it to the clinic operator.
    $joinPackageReadProbe = $null
    try {
        $joinPackageReadProbe = [IO.File]::Open(
            $joinPackage,
            [IO.FileMode]::Open,
            [IO.FileAccess]::Read,
            [IO.FileShare]::Read
        )
        if ($joinPackageReadProbe.Length -le 0) {
            throw 'The clinic join ZIP is empty.'
        }
    }
    catch {
        $packageAcl = (Get-Acl -LiteralPath $joinPackage -ErrorAction SilentlyContinue | Format-List Owner,AccessToString | Out-String).Trim()
        $directoryAcl = (Get-Acl -LiteralPath $joinDirectory -ErrorAction SilentlyContinue | Format-List Owner,AccessToString | Out-String).Trim()
        throw "The current installer identity '$setupUserSid' cannot read the completed clinic join ZIP '$joinPackage'. File ACL: $packageAcl Directory ACL: $directoryAcl Original error: $($_.Exception.ToString())"
    }
    finally {
        if ($joinPackageReadProbe) { $joinPackageReadProbe.Dispose() }
    }

    $joinPackageHash = (Get-FileHash -LiteralPath $joinPackage -Algorithm SHA256).Hash
    $caHash = (Get-FileHash -LiteralPath $rootDerCertificate -Algorithm SHA256).Hash.ToUpperInvariant()
    $caPin = $caHash.Substring($caHash.Length - 16)
    Write-Host ''
    Write-Host '[CLIENT JOIN PACKAGE]' -ForegroundColor Green
    Write-Host "File: $joinPackage"
    Write-Host "CA verification code (last 16 SHA-256 characters): $caPin" -ForegroundColor Yellow
    Write-Host "Package SHA-256: $joinPackageHash"
    Write-Host 'Copy this ZIP to a trusted USB drive. Employee PC setup will request it and verify the CA code.'
}
finally {
    Remove-Item -LiteralPath $joinWork -Recurse -Force -ErrorAction SilentlyContinue
}

$hostsFile = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
$hostsText = if (Test-Path $hostsFile) { Get-Content -LiteralPath $hostsFile -Raw } else { '' }
$hostsText = [regex]::Replace($hostsText, '(?im)^\s*\d{1,3}(?:\.\d{1,3}){3}\s+vetmed\.local(?:\s+.*)?$', '')
$hostsText = $hostsText.TrimEnd() + [Environment]::NewLine + "127.0.0.1 vetmed.local" + [Environment]::NewLine
[IO.File]::WriteAllText($hostsFile, $hostsText, (New-Object System.Text.UTF8Encoding($false)))
ipconfig.exe /flushdns *> $null

Get-NetFirewallRule -DisplayName 'Vet med API LAN HTTPS' -ErrorAction SilentlyContinue |
    Remove-NetFirewallRule -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName 'Vet med API LAN HTTPS' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 -Profile Private -InterfaceAlias $script:VetMedServerInterfaceAlias -RemoteAddress LocalSubnet | Out-Null

Write-Host '[Vet med] Registering and starting the clinic API...' -ForegroundColor Cyan
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ScriptsRoot 'install-api-task.ps1') -EnvFile 'apps/server/.env'
if ($LASTEXITCODE -ne 0) { throw 'The Vet med API Windows service could not be registered. Review the setup logs under ProgramData\VetMed\apps\server\data\logs.' }

$probe = @'
import json, ssl, sys, time, urllib.request
url = "https://vetmed.local:8765/health/ready"
context = ssl.create_default_context()
last = None
for _ in range(180):
    try:
        with urllib.request.urlopen(url, timeout=3, context=context) as response:
            body = json.loads(response.read().decode("utf-8"))
            if response.status == 200 and body.get("status") == "ready":
                print("Local API is ready.")
                raise SystemExit(0)
            last = body
    except Exception as exc:
        last = f"{type(exc).__name__}: {exc}"
    time.sleep(2)
print(f"Local API did not become ready after a 6-minute probe: {last}", file=sys.stderr)
raise SystemExit(1)
'@
$probePath = Join-Path $env:TEMP ("VetMed-Readiness-" + [guid]::NewGuid().ToString('N') + '.py')
try {
    # Pass the probe as a file. Windows PowerShell 5.1 can strip nested quotes
    # when forwarding a multiline -c argument to a native executable.
    [IO.File]::WriteAllText($probePath, $probe, (New-Object System.Text.UTF8Encoding($false)))
    & $VenvPython $probePath
    if ($LASTEXITCODE -ne 0) { throw 'Vet med server setup completed, but the API readiness check failed.' }
}
finally {
    Remove-Item -LiteralPath $probePath -Force -ErrorAction SilentlyContinue
}

Write-Host ''
Write-Host '[READY] Vet med local server is installed and running.' -ForegroundColor Green
Write-Host "Clinic server address: https://vetmed.local:8765"
Write-Host "LAN address for this PC: $serverIp"
Write-Host "Database: PostgreSQL 17 on localhost:$PostgresPort"
Write-Host 'Only this PC is configured as the clinic host. Other PCs must join this host, not create separate clinic databases.'
if (!$backupDirectory) { Write-Warning 'No separate data drive was found. Automatic backup is disabled until a separate backup destination is configured.' }

# The bootstrap token is a one-time secret. Stop the protected transcript before
# displaying it so the token is never written to setup.log or ordinary logs.
Stop-Transcript | Out-Null
if ($ShowBootstrapToken) {
    $bootstrapTokenFile = Join-Path $DataRoot 'bootstrap.token'
    if (Test-Path -LiteralPath $bootstrapTokenFile -PathType Leaf) {
        $bootstrapTokenScript = Join-Path $ScriptsRoot 'show-bootstrap-token.ps1'
        if (!(Test-Path -LiteralPath $bootstrapTokenScript -PathType Leaf)) {
            throw 'The one-time manager token display helper is missing from the installed server scripts.'
        }
        Write-Host ''
        Write-Host '[VET MED] Copy the one-time manager token from this PowerShell window.' -ForegroundColor Yellow
        & $bootstrapTokenScript -WaitForCopy
    } else {
        Write-Host '[INFO] The one-time manager token has already been consumed. Use the existing manager login.' -ForegroundColor Cyan
    }
}
