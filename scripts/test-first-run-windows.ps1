#requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallerPath,
    [string]$PostgresInstallerPath = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:OS -ne 'Windows_NT') {
    throw 'A clean Windows runner is required.'
}

$InstallerPath = (Resolve-Path -LiteralPath $InstallerPath).Path
$InstallDir = Join-Path $env:ProgramFiles 'Vet med'
$PackageRoot = Join-Path $InstallDir 'resources\server-package'
$SetupScript = Join-Path $PackageRoot 'scripts\first-run-local-server.ps1'
$ProgramDataRoot = Join-Path $env:ProgramData 'VetMed'
$ServerRoot = Join-Path $ProgramDataRoot 'apps\server'
$SecretsRoot = Join-Path $ProgramDataRoot 'secrets'
$UseIsolatedPostgresInstaller = ![string]::IsNullOrWhiteSpace($PostgresInstallerPath)
$ImagePostgresServiceName = 'postgresql-x64-14'
$ImagePostgresRoot = Join-Path $env:ProgramFiles 'PostgreSQL\14'
$PostgresInstallRoot = if ($UseIsolatedPostgresInstaller) {
    Join-Path $env:ProgramFiles 'VetMedPostgreSQL17-CI'
} else {
    $ImagePostgresRoot
}
if ($UseIsolatedPostgresInstaller) {
    $PostgresInstallerPath = (Resolve-Path -LiteralPath $PostgresInstallerPath -ErrorAction Stop).Path
    $installerSignature = Get-AuthenticodeSignature -FilePath $PostgresInstallerPath
    if ($installerSignature.Status -ne 'Valid') {
        throw "The downloaded PostgreSQL 17 installer signature is not valid: $($installerSignature.Status)"
    }
}
$PostgresBin = Join-Path $PostgresInstallRoot 'bin'
$Psql = Join-Path $PostgresBin 'psql.exe'
$PgReady = Join-Path $PostgresBin 'pg_isready.exe'
$PostgresServiceName = 'VetMedPostgreSQL17'
$PostgresPort = 55432
$ApiTaskName = 'VetMed API'
$ApiUrl = 'https://vetmed.local:8765/health/ready'

function Invoke-CheckedProcess {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$ArgumentList
    )
    & $FilePath @ArgumentList
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed: $FilePath (exit code $LASTEXITCODE)."
    }
}

function Wait-ForApi {
    param([int]$TimeoutSeconds = 180)
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    $lastError = 'No response'
    while ([DateTime]::UtcNow -lt $deadline) {
        try {
            $response = Invoke-RestMethod -Uri $ApiUrl -TimeoutSec 5
            if (
                $response.status -eq 'ready' -and
                $response.database -eq 'reachable' -and
                $response.storage -eq 'writable'
            ) {
                Write-Host '[PASS] Local HTTPS API readiness and PostgreSQL connectivity.' -ForegroundColor Green
                return
            }
            $lastError = "Unexpected readiness payload: $($response | ConvertTo-Json -Compress)"
        }
        catch {
            $lastError = $_.Exception.Message
        }
        Start-Sleep -Seconds 2
    }
    throw "Local API readiness failed after $TimeoutSeconds seconds: $lastError"
}

function Protect-VetMedDiagnosticText {
    param([AllowNull()][string]$Text)

    if ($null -eq $Text) { return '' }
    $safeText = $Text
    $secretDirectory = Join-Path $ProgramDataRoot 'secrets'
    foreach ($secretName in @(
        'postgres-superuser.secret',
        'postgres-service.secret',
        'database-app.secret',
        'database-runtime.secret',
        'database-migration-url.secret'
    )) {
        $secretPath = Join-Path $secretDirectory $secretName
        if (!(Test-Path -LiteralPath $secretPath -PathType Leaf)) { continue }
        try {
            $secret = (Get-Content -LiteralPath $secretPath -Raw -ErrorAction Stop).Trim()
            if ($secret.Length -gt 0) {
                $safeText = $safeText.Replace($secret, '[REDACTED]')
                try {
                    $escapedSecret = [Uri]::EscapeDataString($secret)
                    if ($escapedSecret -ne $secret) {
                        $safeText = $safeText.Replace($escapedSecret, '[REDACTED]')
                    }
                } catch { }
            }
        } catch {
            # Never print credentials if a protected-secret read fails.
        }
    }

    $safeText = [regex]::Replace(
        $safeText,
        '(?i)(password|passwd|pwd|secret|token)(\s*[=:]\s*)("[^"]*"|''[^'']*''|[^\s;,]+)',
        '$1$2[REDACTED]'
    )
    $safeText = [regex]::Replace(
        $safeText,
        '(?i)(postgres(?:ql)?(?:\+\w+)?://[^:/@\s]+:)[^@/\s]+@',
        '$1[REDACTED]@'
    )
    return $safeText
}

function Write-ApiTaskDiagnostics {
    param([Parameter(Mandatory = $true)][string]$Reason)

    Write-Host ''
    Write-Host '========== Vet med API startup diagnostics ==========' -ForegroundColor Yellow
    Write-Host "Failure: $(Protect-VetMedDiagnosticText $Reason)"

    $taskName = 'VetMed API'
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task) {
        Write-Host "[TASK] State=$($task.State); User=$($task.Principal.UserId); LogonType=$($task.Principal.LogonType)"
        foreach ($action in @($task.Actions)) {
            Write-Host "[TASK ACTION] Execute=$($action.Execute); Arguments=$(Protect-VetMedDiagnosticText ([string]$action.Arguments)); WorkingDirectory=$($action.WorkingDirectory)"
        }
        try {
            $taskInfo = Get-ScheduledTaskInfo -TaskName $taskName -ErrorAction Stop
            $resultCode = [int64]$taskInfo.LastTaskResult
            $resultHex = '0x{0:X8}' -f ($resultCode -band 0xffffffff)
            Write-Host "[TASK INFO] LastRunTime=$($taskInfo.LastRunTime); LastTaskResult=$resultCode ($resultHex); NextRunTime=$($taskInfo.NextRunTime); MissedRuns=$($taskInfo.NumberOfMissedRuns)"
        } catch {
            Write-Host "[TASK INFO ERROR] $(Protect-VetMedDiagnosticText $_.Exception.Message)"
        }
    } else {
        Write-Host '[TASK] VetMed API scheduled task does not exist.'
    }

    $postgres = Get-Service -Name 'VetMedPostgreSQL17' -ErrorAction SilentlyContinue
    if ($postgres) {
        Write-Host "[POSTGRES SERVICE] Name=$($postgres.Name); Status=$($postgres.Status)"
    } else {
        Write-Host '[POSTGRES SERVICE] VetMedPostgreSQL17 not found.'
    }

    $serverRoot = Join-Path $ProgramDataRoot 'apps\server'
    $dataRoot = Join-Path $ProgramDataRoot 'data'
    $paths = @(
        (Join-Path $serverRoot '.env'),
        (Join-Path $ProgramDataRoot 'scripts\run-api-service.ps1'),
        (Join-Path $serverRoot '.venv\Scripts\python.exe'),
        (Join-Path $serverRoot 'certs'),
        (Join-Path $serverRoot 'certs\vetmed-server.crt.pem'),
        (Join-Path $serverRoot 'certs\vetmed-server.key.pem'),
        $dataRoot,
        (Join-Path $dataRoot 'logs')
    )
    foreach ($path in $paths) {
        if (Test-Path -LiteralPath $path) {
            Write-Host "[ACL] $path"
            $aclOutput = @(& icacls.exe $path 2>&1)
            foreach ($line in $aclOutput) {
                Write-Host (Protect-VetMedDiagnosticText ([string]$line))
            }
        } else {
            Write-Host "[MISSING] $path"
        }
    }

    $apiLogDirectory = Join-Path $dataRoot 'logs'
    $apiLogs = @()
    if (Test-Path -LiteralPath $apiLogDirectory -PathType Container) {
        $apiLogs = @(Get-ChildItem -LiteralPath $apiLogDirectory -Filter 'api-*' -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 3)
    }
    if ($apiLogs.Count -eq 0) {
        Write-Host '[API LOG] No api-*.log file was created. The service may have exited before opening its log.'
    } else {
        foreach ($apiLog in $apiLogs) {
            Write-Host "[API LOG] $($apiLog.FullName) ($($apiLog.Length) bytes; modified $($apiLog.LastWriteTime))"
            Get-Content -LiteralPath $apiLog.FullName -Tail 45 -ErrorAction SilentlyContinue | ForEach-Object {
                Write-Host (Protect-VetMedDiagnosticText ([string]$_))
            }
        }
    }

    try {
        $listeners = @(Get-NetTCPConnection -State Listen -LocalPort 8765 -ErrorAction SilentlyContinue)
        if ($listeners.Count -eq 0) {
            $netstatListeners = @(netstat.exe -ano -p tcp 2>$null | Select-String -Pattern '[:.]8765\s+.*LISTENING')
            if ($netstatListeners.Count -eq 0) {
                Write-Host '[PORT] Nothing is listening on TCP 8765.'
            } else {
                foreach ($line in $netstatListeners) {
                    Write-Host "[PORT] $(Protect-VetMedDiagnosticText ([string]$line))"
                }
            }
        } else {
            foreach ($listener in $listeners) {
                Write-Host "[PORT] LocalAddress=$($listener.LocalAddress); LocalPort=$($listener.LocalPort); OwningProcess=$($listener.OwningProcess)"
            }
        }
    } catch {
        Write-Host "[PORT CHECK ERROR] $(Protect-VetMedDiagnosticText $_.Exception.Message)"
    }

    $serviceProcesses = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -in @('python.exe', 'powershell.exe') -and $_.CommandLine -match 'VetMed|Vet med'
    })
    if ($serviceProcesses.Count -eq 0) {
        Write-Host '[PROCESS] No Vet med Python/PowerShell service process is currently visible.'
    } else {
        foreach ($process in $serviceProcesses) {
            $commandLine = Protect-VetMedDiagnosticText ([string]$process.CommandLine)
            Write-Host "[PROCESS] Name=$($process.Name); PID=$($process.ProcessId); ParentPID=$($process.ParentProcessId); Path=$($process.ExecutablePath); CommandLine=$commandLine"
        }
    }

    try {
        $events = @(Get-WinEvent -FilterHashtable @{
            LogName = 'Microsoft-Windows-TaskScheduler/Operational'
            StartTime = (Get-Date).AddMinutes(-30)
        } -ErrorAction Stop | Where-Object {
            $_.Message -match 'VetMed API'
        } | Sort-Object TimeCreated | Select-Object -Last 12)
        if ($events.Count -eq 0) {
            Write-Host '[TASK SCHEDULER EVENTS] No matching events found in the last 30 minutes.'
        } else {
            foreach ($event in $events) {
                Write-Host "[TASK EVENT] $($event.TimeCreated) ID=$($event.Id) Level=$($event.LevelDisplayName)"
                Write-Host (Protect-VetMedDiagnosticText ([string]$event.Message))
            }
        }
    } catch {
        Write-Host "[TASK SCHEDULER EVENTS ERROR] $(Protect-VetMedDiagnosticText $_.Exception.Message)"
    }

    Write-Host '========== End Vet med API startup diagnostics ==========' -ForegroundColor Yellow
    Write-Host ''
}

# The image PostgreSQL 14 instance is preserved. The Vet med test gets a
# separate installation root, database directory and Windows service.
if ($UseIsolatedPostgresInstaller) {
    $imageService = Get-Service -Name $ImagePostgresServiceName -ErrorAction Stop
    $imageServiceDetails = Get-CimInstance -ClassName Win32_Service -Filter "Name='$ImagePostgresServiceName'" -ErrorAction Stop
    if ($imageService.Status -ne 'Stopped' -or $imageServiceDetails.StartMode -ne 'Disabled') {
        throw 'The image PostgreSQL 14 service must remain stopped and disabled. Refusing to change or reuse it.'
    }
    $expectedImagePath = Join-Path $env:ProgramFiles 'PostgreSQL\14\bin\pg_ctl.exe'
    if ([string]$imageServiceDetails.PathName -notmatch [regex]::Escape($expectedImagePath)) {
        throw "The image PostgreSQL 14 service points to an unexpected path: $($imageServiceDetails.PathName)"
    }
    if (!(Test-Path -LiteralPath $ImagePostgresRoot -PathType Container)) {
        throw "The preserved image PostgreSQL 14 directory is missing: $ImagePostgresRoot"
    }
} else {
    $imageService = Get-Service -Name $ImagePostgresServiceName -ErrorAction SilentlyContinue
    if ($imageService) {
        throw 'The default clean first-run test cannot reuse an image PostgreSQL service. Use isolated installer mode.'
    }
}

$existingPostgresServices = @(Get-Service -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -match '(?i)postgresql|vetmedpostgres' -and
    (!$UseIsolatedPostgresInstaller -or $_.Name -ine $ImagePostgresServiceName)
})
if ($existingPostgresServices.Count -gt 0) {
    $serviceNames = ($existingPostgresServices | ForEach-Object { $_.Name }) -join ', '
    throw "Unexpected PostgreSQL services already exist: $serviceNames"
}
$existingPostgresProcesses = @(Get-Process -Name postgres,pg_ctl -ErrorAction SilentlyContinue)
if ($existingPostgresProcesses.Count -gt 0) {
    throw 'PostgreSQL server processes are already running; refusing to change any existing instance.'
}
if (Test-Path -LiteralPath $PostgresInstallRoot) {
    throw "The new Vet med PostgreSQL 17 installation path already exists: $PostgresInstallRoot"
}
if (Test-Path -LiteralPath $InstallDir) {
    throw "The Windows runner is not clean: $InstallDir already exists."
}
if (Test-Path -LiteralPath $ProgramDataRoot) {
    $remaining = @(Get-ChildItem -LiteralPath $ProgramDataRoot -Force -ErrorAction SilentlyContinue)
    if ($remaining.Count -gt 0) {
        throw "The Windows runner has existing VetMed ProgramData and cannot be treated as a clean first run."
    }
    Remove-Item -LiteralPath $ProgramDataRoot -Force
}
foreach ($port in @(5432, 5433, $PostgresPort)) {
    $portProbe = New-Object System.Net.Sockets.TcpClient
    try {
        $connect = $portProbe.BeginConnect('127.0.0.1', $port, $null, $null)
        if ($connect.AsyncWaitHandle.WaitOne(1000) -and $portProbe.Connected) {
            throw "TCP port $port is already occupied; refusing to change another service."
        }
    }
    finally {
        $portProbe.Dispose()
    }
}
$existingPostgres17Service = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
$defaultPostgres17Root = Join-Path $env:ProgramFiles 'PostgreSQL\17'
$managedPostgres17Service = Get-Service -Name $PostgresServiceName -ErrorAction SilentlyContinue
if ($existingPostgres17Service -or (Test-Path -LiteralPath $defaultPostgres17Root)) {
    throw 'An unmanaged PostgreSQL 17 installation is already present; refusing to run a first-run install test on this runner.'
}
if ($managedPostgres17Service) {
    throw 'The Vet med PostgreSQL 17 service already exists; refusing to reuse it in the clean first-run test.'
}
$registryRoots = @(
    'HKLM:\SOFTWARE\PostgreSQL\Installations',
    'HKLM:\SOFTWARE\WOW6432Node\PostgreSQL\Installations'
)
foreach ($registryRoot in $registryRoots) {
    if (!(Test-Path -LiteralPath $registryRoot)) { continue }
    foreach ($key in @(Get-ChildItem -LiteralPath $registryRoot -ErrorAction Stop)) {
        $properties = Get-ItemProperty -LiteralPath $key.PSPath -ErrorAction Stop
        $versionProperty = $properties.PSObject.Properties['Version']
        $majorProperty = $properties.PSObject.Properties['VersionMajor']
        $version = if ($null -eq $versionProperty) { '' } else { [string]$versionProperty.Value }
        $major = if ($null -eq $majorProperty) { '' } else { [string]$majorProperty.Value }
        if ($major -eq '17' -or $version -match '^17(?:\.|$)') {
            throw "PostgreSQL 17 is already registered in Windows installation inventory ($($key.PSChildName)); refusing to adopt or overwrite it."
        }
    }
}

Write-Host '[INFO] Installing the Vet med desktop payload without bypassing its first-run test script.' -ForegroundColor Cyan
$previousSkipFlag = $env:VETMED_SKIP_SERVER_SETUP
$env:VETMED_SKIP_SERVER_SETUP = '1'
try {
    $install = Start-Process -FilePath $InstallerPath -ArgumentList '/S' -Wait -PassThru
}
finally {
    if ($null -eq $previousSkipFlag) {
        Remove-Item Env:VETMED_SKIP_SERVER_SETUP -ErrorAction SilentlyContinue
    }
    else {
        $env:VETMED_SKIP_SERVER_SETUP = $previousSkipFlag
    }
}
if ($install.ExitCode -ne 0) {
    throw "Vet med NSIS installation failed with exit code $($install.ExitCode)."
}
if (!(Test-Path -LiteralPath $SetupScript -PathType Leaf)) {
    throw "Installer did not include the first-run provisioning script: $SetupScript"
}
Write-Host '[PASS] Desktop installer and server payload are present.' -ForegroundColor Green

# Do not initialize or register a hand-made PostgreSQL cluster. Let the shipped
# first-run setup download the checksum- and signature-verified EDB installer.
$PowerShellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$setupArgs = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $SetupScript + '" -PackageRoot "' + $PackageRoot + '"'
if ($UseIsolatedPostgresInstaller) {
    $setupArgs += ' -PostgresInstallRoot "' + $PostgresInstallRoot + '" -PostgresInstallerPath "' + $PostgresInstallerPath + '"'
}

# GitHub Actions runs this test from PowerShell 7, but the shipped NSIS hook
# starts Windows PowerShell 5.1. PowerShell 7 prepends its own module folders
# to PSModulePath; inheriting that mixed path in Windows PowerShell 5.1 can
# load duplicate ObjectSecurity type members before the setup script starts.
# Use the native Windows PowerShell module locations for this child process,
# then restore the caller's environment immediately afterward.
$windowsPowerShellModulePaths = @(
    @(
        (Join-Path $env:USERPROFILE 'Documents\WindowsPowerShell\Modules')
        (Join-Path $env:ProgramFiles 'WindowsPowerShell\Modules')
        (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\Modules')
    ) | Where-Object { Test-Path -LiteralPath $_ -PathType Container }
)
if ($windowsPowerShellModulePaths.Count -eq 0) {
    throw 'Could not locate the native Windows PowerShell module directories.'
}

# Configure only the disposable GitHub-hosted Windows 2022 runner for the clinic-LAN
# acceptance precondition. Production setup still rejects Public networks.
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'Changing a Windows network category is permitted only on a disposable GitHub-hosted runner.'
}
$runnerOs = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
if ([string]$runnerOs.Caption -notmatch 'Windows Server 2022') {
    throw "Private-network test preparation is restricted to the isolated Windows Server 2022 runner; detected '$($runnerOs.Caption)'."
}

$eligibleProfiles = @()
foreach ($profile in @(Get-NetConnectionProfile -ErrorAction Stop)) {
    if ($profile.NetworkCategory -eq 'DomainAuthenticated') { continue }

    $configuration = Get-NetIPConfiguration -InterfaceIndex $profile.InterfaceIndex -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (!$configuration -or !$configuration.IPv4DefaultGateway) { continue }

    $ipv4Addresses = @($configuration.IPv4Address | Where-Object {
        $_.IPAddress -and
        $_.IPAddress -notlike '127.*' -and
        $_.IPAddress -notlike '169.254.*'
    })
    if ($ipv4Addresses.Count -eq 0) { continue }

    $interface = Get-NetIPInterface -InterfaceIndex $profile.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (!$interface -or $interface.ConnectionState -ne 'Connected') { continue }

    $defaultRoutes = @(Get-NetRoute -InterfaceIndex $profile.InterfaceIndex -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue)
    $routeMetric = if ($defaultRoutes.Count -gt 0) {
        [int](($defaultRoutes | Measure-Object -Property RouteMetric -Minimum).Minimum)
    } else {
        9999
    }
    $eligibleProfiles += [pscustomobject]@{
        Profile = $profile
        InterfaceMetric = [int]$interface.InterfaceMetric
        RouteMetric = $routeMetric
        Address = [string]$ipv4Addresses[0].IPAddress
    }
}
if ($eligibleProfiles.Count -eq 0) {
    throw 'The disposable Windows runner has no connected IPv4 interface with a default route; it cannot represent the clinic LAN acceptance environment.'
}
$selectedProfile = $eligibleProfiles |
    Sort-Object InterfaceMetric, RouteMetric |
    Select-Object -First 1
$profile = $selectedProfile.Profile
if ($profile.NetworkCategory -ne 'Private') {
    Set-NetConnectionProfile -InterfaceIndex $profile.InterfaceIndex -NetworkCategory Private -ErrorAction Stop
}
$verifiedProfile = Get-NetConnectionProfile -InterfaceIndex $profile.InterfaceIndex -ErrorAction Stop
if ($verifiedProfile.NetworkCategory -ne 'Private') {
    throw "Could not prepare the isolated runner's clinic test interface as Private (actual category: $($verifiedProfile.NetworkCategory))."
}
Write-Host "[PASS] Disposable runner interface '$($profile.InterfaceAlias)' ($($selectedProfile.Address)) is Private for clinic-LAN acceptance." -ForegroundColor Green

Write-Host '[INFO] Running the actual clean-machine PostgreSQL/API first-run provisioning flow.' -ForegroundColor Cyan
$previousPSModulePath = $env:PSModulePath
try {
    $env:PSModulePath = $windowsPowerShellModulePaths -join [IO.Path]::PathSeparator
    $setup = Start-Process -FilePath $PowerShellExe -ArgumentList $setupArgs -Wait -PassThru -NoNewWindow
}
finally {
    if ($null -eq $previousPSModulePath) {
        Remove-Item Env:PSModulePath -ErrorAction SilentlyContinue
    }
    else {
        $env:PSModulePath = $previousPSModulePath
    }
}
if ($setup.ExitCode -ne 0) {
    $log = Join-Path $ProgramDataRoot 'setup.log'
    if (Test-Path -LiteralPath $log) {
        try {
            Get-Content -LiteralPath $log -Tail 120 -ErrorAction Stop
        }
        catch {
            Write-Warning "The protected setup log exists but the test process could not read it: $($_.Exception.Message)"
            Write-Warning 'The original first-run failure is preserved below; a log ACL/read failure must not replace its root cause.'
            & icacls.exe $log 2>&1 | ForEach-Object { Write-Host $_ }
        }
    }
    Write-ApiTaskDiagnostics -Reason "First-run provisioning exited with code $($setup.ExitCode)."
    throw "First-run provisioning failed with exit code $($setup.ExitCode)."
}

$bootstrapTokenFile = Join-Path $ProgramDataRoot 'data\bootstrap.token'
if (!(Test-Path -LiteralPath $bootstrapTokenFile -PathType Leaf)) {
    throw 'Fresh Local V1 first-run did not create the one-time administrator bootstrap token.'
}
$bootstrapTokenHelper = Join-Path $ProgramDataRoot 'scripts\show-bootstrap-token.ps1'
if (!(Test-Path -LiteralPath $bootstrapTokenHelper -PathType Leaf)) {
    throw 'Fresh Local V1 first-run did not install the administrator bootstrap-token display helper.'
}
Write-Host '[PASS] Fresh host setup created the one-time administrator token and installed its local-only display helper.' -ForegroundColor Green

$clinicCaPath = Join-Path $ServerRoot 'certs\vetmed-root-ca.cer'
if (!(Test-Path -LiteralPath $clinicCaPath -PathType Leaf)) {
    throw "The first-run setup did not leave the public clinic CA certificate at $clinicCaPath."
}
$clinicCa = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($clinicCaPath)
$clinicCaThumbprint = $clinicCa.Thumbprint
$clinicCaRawData = [Convert]::ToBase64String($clinicCa.RawData)
$machineRootStore = [System.Security.Cryptography.X509Certificates.X509Store]::new(
    [System.Security.Cryptography.X509Certificates.StoreName]::Root,
    [System.Security.Cryptography.X509Certificates.StoreLocation]::LocalMachine
)
try {
    $machineRootStore.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadOnly)
    $machineMatches = $machineRootStore.Certificates.Find(
        [System.Security.Cryptography.X509Certificates.X509FindType]::FindByThumbprint,
        $clinicCa.Thumbprint,
        $false
    )
    $expectedCaBytes = [Convert]::ToBase64String($clinicCa.RawData)
    $exactMachineMatches = @($machineMatches | Where-Object {
        [Convert]::ToBase64String($_.RawData) -ceq $expectedCaBytes
    })
    if ($exactMachineMatches.Count -lt 1) {
        throw "The exact clinic CA certificate is not present in LocalMachine\Root (thumbprint $($clinicCa.Thumbprint))."
    }
    Write-Host '[PASS] Clinic CA is installed in LocalMachine\Root; trust is machine-wide, not limited to the installer account.' -ForegroundColor Green
}
finally {
    $machineRootStore.Close()
    $machineRootStore.Dispose()
    $clinicCa.Dispose()
}

$service = Get-Service -Name $PostgresServiceName -ErrorAction Stop
if ($service.Status -ne 'Running') {
    throw "The provisioned PostgreSQL service is not running: $($service.Status)."
}
$serviceDetails = Get-CimInstance -ClassName Win32_Service -Filter "Name='$PostgresServiceName'" -ErrorAction Stop
if ([string]$serviceDetails.StartName -notmatch '(?i)(^|\\)VetMedPostgres$') {
    throw "The dedicated PostgreSQL service is running under an unexpected identity: $($serviceDetails.StartName)."
}
if (!(Test-Path -LiteralPath $Psql -PathType Leaf) -or !(Test-Path -LiteralPath $PgReady -PathType Leaf)) {
    throw 'The real first-run path did not install PostgreSQL command-line tools.'
}
$psqlVersion = (& $Psql --version).Trim()
if ($LASTEXITCODE -ne 0 -or $psqlVersion -notmatch '\(PostgreSQL\)\s+17\.') {
    throw "Expected PostgreSQL 17 client tools; detected: $psqlVersion"
}
if ($UseIsolatedPostgresInstaller) {
    Write-Host '[PASS] The isolated EDB PostgreSQL 17 instance and Vet med service started.' -ForegroundColor Green
} else {
    Write-Host '[PASS] The EDB downloader installed PostgreSQL 17 and the dedicated service started.' -ForegroundColor Green
}

$superSecretFile = Join-Path $SecretsRoot 'postgres-superuser.secret'
$runtimeSecretFile = Join-Path $SecretsRoot 'database-runtime.secret'
foreach ($secretFile in @($superSecretFile, $runtimeSecretFile)) {
    if (!(Test-Path -LiteralPath $secretFile -PathType Leaf)) {
        throw "First-run provisioning did not create a protected credential file: $secretFile"
    }
}
$superPassword = (Get-Content -LiteralPath $superSecretFile -Raw).Trim()
$runtimePassword = (Get-Content -LiteralPath $runtimeSecretFile -Raw).Trim()
if (!$superPassword -or !$runtimePassword) {
    throw 'A provisioned PostgreSQL credential file is empty.'
}

$ServerPython = Join-Path $ServerRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $ServerPython -PathType Leaf)) {
    throw 'The Local server Python environment is missing after first-run provisioning.'
}
Push-Location $ServerRoot
try {
    $expectedMigrationHead = (& $ServerPython -c 'from alembic.config import Config; from alembic.script import ScriptDirectory; print(ScriptDirectory.from_config(Config("alembic.ini")).get_current_head())').Trim()
    $expectedMigrationExit = $LASTEXITCODE
}
finally {
    Pop-Location
}
if ($expectedMigrationExit -ne 0 -or [string]::IsNullOrWhiteSpace($expectedMigrationHead)) {
    throw 'Could not resolve the latest Alembic migration bundled with the Local server.'
}

$env:PGPASSWORD = $superPassword
try {
    $serverVersion = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW server_version_num').Trim()
    if ($LASTEXITCODE -ne 0 -or [int]$serverVersion -lt 170000 -or [int]$serverVersion -ge 180000) {
        throw "Expected a PostgreSQL 17 server; server_version_num was '$serverVersion'."
    }
    $dataDirectory = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW data_directory').Trim()
    $expectedDataDirectory = [IO.Path]::GetFullPath((Join-Path $PostgresInstallRoot 'data')).TrimEnd('\')
    if ($LASTEXITCODE -ne 0 -or [IO.Path]::GetFullPath($dataDirectory).TrimEnd('\') -ine $expectedDataDirectory) {
        throw "PostgreSQL data_directory '$dataDirectory' does not match the isolated Vet med data directory '$expectedDataDirectory'."
    }
    $configuredPort = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW port').Trim()
    if ($LASTEXITCODE -ne 0 -or $configuredPort -cne "$PostgresPort") {
        throw "PostgreSQL is configured on unexpected port '$configuredPort'."
    }
    $listenAddresses = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc 'SHOW listen_addresses').Trim()
    if ($LASTEXITCODE -ne 0 -or $listenAddresses -cne '127.0.0.1') {
        throw "PostgreSQL must listen only on 127.0.0.1; detected '$listenAddresses'."
    }
    $postgresListeners = @(Get-NetTCPConnection -State Listen -LocalPort $PostgresPort -ErrorAction Stop)
    if ($postgresListeners.Count -eq 0 -or @($postgresListeners | Where-Object { $_.LocalAddress -cne '127.0.0.1' }).Count -gt 0) {
        $listenerAddresses = ($postgresListeners | Select-Object -ExpandProperty LocalAddress -Unique) -join ', '
        throw "PostgreSQL TCP/$PostgresPort is not loopback-only (listeners: $listenerAddresses)."
    }
    $migrationHead = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d vetmed -tAc 'SELECT version_num FROM alembic_version').Trim()
    if ($LASTEXITCODE -ne 0 -or $migrationHead -cne $expectedMigrationHead) {
        throw "Fresh clinic database did not reach the bundled migration head '$expectedMigrationHead' (found '$migrationHead')."
    }
    $databaseOwner = (& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -tAc "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = 'vetmed'").Trim()
    if ($LASTEXITCODE -ne 0 -or $databaseOwner -cne 'vetmed') {
        throw "Vet med database owner is not the dedicated migration role (found '$databaseOwner')."
    }
}
finally {
    $env:PGPASSWORD = ''
}
Write-Host '[PASS] PostgreSQL 17 database is fresh, migration-complete, and owned by the migration role.' -ForegroundColor Green

# Verify the API uses the restricted runtime database role, not the migration
# or superuser credential, and cannot create schema objects.
$env:PGPASSWORD = $runtimePassword
try {
    $runtimeUser = (& $Psql -h 127.0.0.1 -p $PostgresPort -U vetmed_app -d vetmed -tAc 'SELECT current_user').Trim()
    if ($LASTEXITCODE -ne 0 -or $runtimeUser -cne 'vetmed_app') {
        throw 'The least-privilege Vet med runtime database account could not connect.'
    }
    $canCreate = (& $Psql -h 127.0.0.1 -p $PostgresPort -U vetmed_app -d vetmed -tAc "SELECT has_schema_privilege(current_user, 'public', 'CREATE')").Trim()
    if ($LASTEXITCODE -ne 0 -or $canCreate -cne 'f') {
        throw 'The runtime database account unexpectedly has CREATE privileges on public.'
    }
}
finally {
    $env:PGPASSWORD = ''
}
Write-Host '[PASS] Runtime database identity is vetmed_app and schema DDL is denied.' -ForegroundColor Green

$task = Get-ScheduledTask -TaskName $ApiTaskName -ErrorAction SilentlyContinue
if (!$task) {
    throw 'The first-run flow did not register the VetMed API scheduled task.'
}
if ($task.Principal.UserId -notmatch 'LOCAL SERVICE|S-1-5-19') {
    throw "VetMed API task is not running as LocalService (found '$($task.Principal.UserId)')."
}
if (@($task.Triggers).Count -lt 1) {
    throw 'VetMed API task has no Windows startup trigger.'
}
if ($task.Settings.RestartCount -lt 1) {
    throw 'VetMed API task does not have automatic restart recovery configured.'
}
Write-Host '[PASS] API task uses LocalService, starts with Windows, and has recovery retries.' -ForegroundColor Green

Wait-ForApi

# Exercise service recovery without rebooting or destroying the hosted runner:
# stop/start the actual PostgreSQL Windows service, then restart the API task.
Stop-ScheduledTask -TaskName $ApiTaskName -ErrorAction SilentlyContinue
$deadline = [DateTime]::UtcNow.AddSeconds(30)
do {
    $task = Get-ScheduledTask -TaskName $ApiTaskName
    if ($task.State -ne 'Running') { break }
    Start-Sleep -Seconds 1
} while ([DateTime]::UtcNow -lt $deadline)
if ((Get-ScheduledTask -TaskName $ApiTaskName).State -eq 'Running') {
    throw 'VetMed API task did not stop for the recovery test.'
}
Stop-Service -Name $PostgresServiceName
$stopped = (Get-Service -Name $PostgresServiceName).Status -eq 'Stopped'
if (!$stopped) {
    throw 'PostgreSQL Windows service did not stop.'
}
Start-Service -Name $PostgresServiceName
$deadline = [DateTime]::UtcNow.AddSeconds(120)
$dbReady = $false
while ([DateTime]::UtcNow -lt $deadline) {
    & $PgReady -h 127.0.0.1 -p $PostgresPort -U postgres -d vetmed *> $null
    if ($LASTEXITCODE -eq 0) {
        $dbReady = $true
        break
    }
    Start-Sleep -Seconds 2
}
if (!$dbReady) {
    throw 'PostgreSQL did not recover after its Windows service restart.'
}
Start-ScheduledTask -TaskName $ApiTaskName
Wait-ForApi
Write-Host '[PASS] PostgreSQL and API both recovered after service restart.' -ForegroundColor Green

# Read the LAN endpoint from the exact join package produced by first-run setup.
# The self-probe below verifies HTTPS on the server's selected LAN address; it is
# deliberately not represented as a second-device LAN acceptance test.
$joinPackagePath = Join-Path $env:PUBLIC 'Documents\Vet med\VetMed-Clinic-Join.zip'
if (!(Test-Path -LiteralPath $joinPackagePath -PathType Leaf)) {
    throw "The local first-run flow did not produce its clinic join package: $joinPackagePath"
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$joinArchive = [System.IO.Compression.ZipFile]::OpenRead($joinPackagePath)
try {
    $joinInfoEntry = $joinArchive.GetEntry('clinic.json')
    if (!$joinInfoEntry) { throw 'The clinic join package does not contain clinic.json.' }
    $joinInfoReader = New-Object System.IO.StreamReader($joinInfoEntry.Open())
    try {
        $clinicJoinInfo = ConvertFrom-Json -InputObject $joinInfoReader.ReadToEnd()
    }
    finally {
        $joinInfoReader.Dispose()
    }
}
finally {
    $joinArchive.Dispose()
}
$clinicServerIp = $null
$clinicServerIpText = [string]$clinicJoinInfo.server_ip
if (![System.Net.IPAddress]::TryParse($clinicServerIpText, [ref]$clinicServerIp) -or
    $clinicServerIp.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
    throw "The generated clinic join package has an invalid LAN IPv4 address: '$clinicServerIpText'."
}
$clinicApiPort = [int]$clinicJoinInfo.api_port
if ($clinicApiPort -lt 1 -or $clinicApiPort -gt 65535) {
    throw "The generated clinic join package has an invalid API port: '$clinicApiPort'."
}
$lanApiUrl = 'https://{0}:{1}/health/ready' -f $clinicServerIp.ToString(), $clinicApiPort

# Verify that the machine-wide CA trust works for a standard employee account,
# not only for the elevated installer account used by this acceptance script.
$standardUserName = 'VetMedCiUser' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$randomPasswordBytes = New-Object byte[] 32
[System.Security.Cryptography.RandomNumberGenerator]::Fill($randomPasswordBytes)
$plainPassword = [Convert]::ToBase64String($randomPasswordBytes) + 'aA1!'
$securePassword = ConvertTo-SecureString -String $plainPassword -AsPlainText -Force
$probeRoot = $null
$probeScript = $null
$probeResult = $null
$probeStdOut = $null
$probeStdErr = $null
$standardUserCreated = $false
$probeBody = @'
$ErrorActionPreference = 'Stop'
try {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object System.Security.Principal.WindowsPrincipal($identity)
    if ($principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "The acceptance probe unexpectedly runs as an Administrator: $($identity.Name)"
    }

    $expectedThumbprint = '__CA_THUMBPRINT__'
    $expectedBytes = '__CA_RAWDATA__'
    if ([string]::IsNullOrWhiteSpace($expectedThumbprint) -or [string]::IsNullOrWhiteSpace($expectedBytes)) {
        throw 'The standard-user probe did not receive the expected clinic CA identity.'
    }
    $store = [System.Security.Cryptography.X509Certificates.X509Store]::new(
        [System.Security.Cryptography.X509Certificates.StoreName]::Root,
        [System.Security.Cryptography.X509Certificates.StoreLocation]::LocalMachine
    )
    try {
        $store.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadOnly)
        $matches = $store.Certificates.Find(
            [System.Security.Cryptography.X509Certificates.X509FindType]::FindByThumbprint,
            $expectedThumbprint,
            $false
        )
        $exactMatches = @($matches | Where-Object {
            [Convert]::ToBase64String($_.RawData) -ceq $expectedBytes
        })
        if ($exactMatches.Count -lt 1) {
            throw "The standard user cannot verify the exact clinic CA in LocalMachine\\Root (thumbprint $expectedThumbprint)."
        }
    }
    finally {
        $store.Close()
        $store.Dispose()
    }

    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $health = Invoke-RestMethod -Uri '__API_URL__' -TimeoutSec 15 -UseBasicParsing
    if ($health.status -ne 'ready' -or $health.database -ne 'reachable' -or $health.storage -ne 'writable') {
        throw "The standard-user localhost HTTPS probe returned an unexpected health response: $($health | ConvertTo-Json -Compress)"
    }

    $lanHealth = Invoke-RestMethod -Uri '__LAN_API_URL__' -TimeoutSec 15 -UseBasicParsing
    if ($lanHealth.status -ne 'ready' -or $lanHealth.database -ne 'reachable' -or $lanHealth.storage -ne 'writable') {
        throw "The standard-user server-LAN-address HTTPS probe returned an unexpected health response: $($lanHealth | ConvertTo-Json -Compress)"
    }

    $successMessage = "[PASS] Standard non-admin user '$($identity.Name)' verified LocalMachine\Root and completed trusted HTTPS health checks on localhost and the server LAN address."
    [IO.File]::WriteAllText('__RESULT_PATH__', $successMessage)
    Write-Output $successMessage
    exit 0
}
catch {
    $diagnostic = $_.Exception.ToString()
    try {
        [IO.File]::WriteAllText('__RESULT_PATH__', $diagnostic)
    }
    catch {
        [Console]::Error.WriteLine("Could not write the standard-user probe diagnostic file: $($_.Exception.Message)")
    }
    # Always emit the original exception too; the parent captures stderr before
    # trying to read the child-writable result marker.
    [Console]::Error.WriteLine($diagnostic)
    exit 1
}
'@
try {
    New-LocalUser -Name $standardUserName -Password $securePassword -PasswordNeverExpires -UserMayNotChangePassword -Description 'Vet med CI TLS test user' | Out-Null
    $standardUserCreated = $true
    $standardPrincipal = New-Object System.Security.Principal.NTAccount($env:COMPUTERNAME, $standardUserName)
    $standardSid = $standardPrincipal.Translate([System.Security.Principal.SecurityIdentifier]).Value
    $adminMembers = @(Get-LocalGroupMember -Group 'Administrators' -ErrorAction Stop | ForEach-Object { $_.SID.Value })
    if ($adminMembers -contains $standardSid) {
        throw 'The temporary employee acceptance account was unexpectedly added to the Administrators group.'
    }

    # The ordinary user's profile TEMP is different from the administrator's.
    # Use an isolated public staging folder and grant only the throwaway test
    # account access to its probe script and result marker.
    $probeRoot = Join-Path $env:PUBLIC ("VetMed-StandardUserProbe-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $probeRoot | Out-Null
    $runnerIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    try {
        $runnerSid = $runnerIdentity.User.Value
    }
    finally {
        $runnerIdentity.Dispose()
    }
    if ([string]::IsNullOrWhiteSpace($runnerSid)) {
        throw 'Could not resolve the Windows SID of the first-run acceptance process.'
    }

    # The CI/setup process reads the child result after running it as a standard
    # user. Grant that exact SID inheritable Full Control; relying only on the
    # Administrators group can fail with filtered/service logon tokens.
    $runnerAce = '*' + $runnerSid + ':(OI)(CI)F'
    $probeAclOutput = @(& icacls.exe $probeRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' $runnerAce "*$($standardSid):(OI)(CI)M" 2>&1)
    $probeAclExitCode = $LASTEXITCODE
    if ($probeAclExitCode -ne 0) {
        throw "Could not configure isolated HTTPS probe ACLs (runner SID $runnerSid; standard user SID $standardSid): $($probeAclOutput -join ' ')"
    }
    $probeScript = Join-Path $probeRoot 'probe.ps1'
    $probeResult = Join-Path $probeRoot 'result.log'
    $probeStdOut = Join-Path $probeRoot 'stdout.log'
    $probeStdErr = Join-Path $probeRoot 'stderr.log'

    # Resolve every placeholder only after the diagnostic destination exists.
    $probeBody = $probeBody.Replace('__CA_THUMBPRINT__', $clinicCaThumbprint).
        Replace('__CA_RAWDATA__', $clinicCaRawData).
        Replace('__API_URL__', $ApiUrl).
        Replace('__LAN_API_URL__', $lanApiUrl).
        Replace('__RESULT_PATH__', $probeResult)

    [IO.File]::WriteAllText($probeScript, $probeBody, (New-Object System.Text.UTF8Encoding($false)))
    $credential = [System.Management.Automation.PSCredential]::new("$env:COMPUTERNAME\$standardUserName", $securePassword)
    $powerShellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $probe = Start-Process -FilePath $powerShellExe -ArgumentList @(
        '-NoProfile',
        '-NonInteractive',
        '-ExecutionPolicy',
        'Bypass',
        '-File',
        ('"' + $probeScript + '"')
    ) -Credential $credential -Wait -PassThru -WindowStyle Hidden -RedirectStandardOutput $probeStdOut -RedirectStandardError $probeStdErr

    if ($probe.ExitCode -ne 0) {
        $probeDiagnostics = @()
        foreach ($diagnosticPath in @($probeStdErr, $probeStdOut, $probeResult)) {
            if (Test-Path -LiteralPath $diagnosticPath -PathType Leaf) {
                try {
                    $diagnosticText = Get-Content -LiteralPath $diagnosticPath -Raw -ErrorAction Stop
                    if (![string]::IsNullOrWhiteSpace($diagnosticText)) { $probeDiagnostics += $diagnosticText.Trim() }
                }
                catch {
                    $probeDiagnostics += "Could not read standard-user probe diagnostics from '$diagnosticPath': $($_.Exception.Message)"
                }
            }
        }
        if ($probeDiagnostics.Count -eq 0) {
            $probeDiagnostics = @('The standard-user probe exited without writing result, stdout, or stderr diagnostics.')
        }
        $probeDetails = $probeDiagnostics -join [Environment]::NewLine
        throw "Standard-user clinic HTTPS acceptance failed (exit $($probe.ExitCode)): $probeDetails"
    }
    $probeSuccessText = $null
    foreach ($successPath in @($probeStdOut, $probeResult)) {
        if (Test-Path -LiteralPath $successPath -PathType Leaf) {
            try {
                $candidateText = Get-Content -LiteralPath $successPath -Raw -ErrorAction Stop
                if ($candidateText -match '\[PASS\] Standard non-admin user') {
                    $probeSuccessText = $candidateText.Trim()
                    break
                }
            }
            catch {
                Write-Warning "Could not read one standard-user success marker '$successPath': $($_.Exception.Message)"
            }
        }
    }
    if ([string]::IsNullOrWhiteSpace($probeSuccessText)) {
        throw 'The standard-user HTTPS probe exited successfully without a readable PASS marker in stdout or its result file.'
    }
    Write-Host $probeSuccessText
}
finally {
    if ($standardUserCreated) {
        Remove-LocalUser -Name $standardUserName -ErrorAction SilentlyContinue
    }
    if ($probeRoot -and (Test-Path -LiteralPath $probeRoot)) {
        Remove-Item -LiteralPath $probeRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
    $plainPassword = $null
    $randomPasswordBytes = $null
    $securePassword = $null
}
Write-Host '[PASS] Ordinary non-admin Windows account can verify the machine CA and reach the clinic API over HTTPS.' -ForegroundColor Green
if ($UseIsolatedPostgresInstaller) {
    $imageServiceAfter = Get-Service -Name $ImagePostgresServiceName -ErrorAction Stop
    $imageServiceDetailsAfter = Get-CimInstance -ClassName Win32_Service -Filter "Name='$ImagePostgresServiceName'" -ErrorAction Stop
    if (
        $imageServiceAfter.Status -ne 'Stopped' -or
        $imageServiceDetailsAfter.StartMode -ne 'Disabled' -or
        [string]$imageServiceDetailsAfter.PathName -cne [string]$imageServiceDetails.PathName -or
        !(Test-Path -LiteralPath $ImagePostgresRoot -PathType Container)
    ) {
        throw 'The original runner PostgreSQL 14 image service or installation changed during the isolated Vet med test.'
    }
    Write-Host '[PASS] Original image PostgreSQL 14 service, path and files remained untouched.' -ForegroundColor Green
}
Write-Host '[PASS] Clean Windows first-run installed PostgreSQL 17, configured the API, migrated the database, enforced DB roles, configured TLS, and passed readiness.' -ForegroundColor Green
Write-Host '[LIMIT] This runner validates a clean provision and service restart, not a full Windows OS reboot or a physical multi-PC clinic LAN.' -ForegroundColor Yellow
