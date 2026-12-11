#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateScript({ Test-Path -LiteralPath $_ -PathType Leaf })]
    [string]$JoinPackagePath,
    [ValidateRange(2, 64)]
    [int]$ConcurrentRequests = 8,
    [ValidateRange(5, 120)]
    [int]$TimeoutSeconds = 20
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Write-Pass {
    param([string]$Message)
    Write-Host "[PASS] $Message" -ForegroundColor Green
}

function Test-TcpPortReachable {
    param(
        [Parameter(Mandatory = $true)][string]$Address,
        [Parameter(Mandatory = $true)][int]$Port,
        [int]$WaitMilliseconds = 2500
    )
    $tcp = New-Object System.Net.Sockets.TcpClient
    try {
        $pending = $tcp.BeginConnect($Address, $Port, $null, $null)
        if (!$pending.AsyncWaitHandle.WaitOne($WaitMilliseconds, $false)) {
            return $false
        }
        try {
            $tcp.EndConnect($pending)
            return $tcp.Connected
        }
        catch {
            return $false
        }
    }
    catch {
        # A refused/unroutable connection is the expected result for a closed port.
        return $false
    }
    finally {
        $tcp.Close()
    }
}

if ($env:OS -ne 'Windows_NT') {
    throw 'The physical LAN client acceptance test must run on a Windows 10/11 client PC.'
}
if (!(Get-Command Get-NetIPAddress -ErrorAction SilentlyContinue)) {
    throw 'Get-NetIPAddress is unavailable; run this test on a supported Windows client.'
}

$joinPackage = (Resolve-Path -LiteralPath $JoinPackagePath -ErrorAction Stop).Path
$work = Join-Path $env:TEMP ("VetMed-LAN-Acceptance-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work -Force | Out-Null
$archive = $null
$reader = $null
$caStream = $null
$caCertificate = $null
$httpHandler = $null
$httpClient = $null

try {
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    Add-Type -AssemblyName System.Net.Http
    $archive = [System.IO.Compression.ZipFile]::OpenRead($joinPackage)
    if ($archive.Entries.Count -ne 2) {
        throw 'The clinic join ZIP must contain exactly clinic.json and vetmed-root-ca.cer.'
    }
    $entryNames = @($archive.Entries | ForEach-Object { $_.FullName })
    $missingEntries = @()
    foreach ($expectedName in @('clinic.json', 'vetmed-root-ca.cer')) {
        if ($entryNames -notcontains $expectedName) { $missingEntries += $expectedName }
    }
    if ($missingEntries.Count -gt 0) {
        throw "The clinic join ZIP is missing required public files: $($missingEntries -join ', ')."
    }

    $infoEntry = $archive.GetEntry('clinic.json')
    $reader = New-Object System.IO.StreamReader($infoEntry.Open())
    try {
        $clinic = ConvertFrom-Json -InputObject $reader.ReadToEnd()
    }
    finally {
        $reader.Dispose()
        $reader = $null
    }

    $caPath = Join-Path $work 'vetmed-root-ca.cer'
    $caEntry = $archive.GetEntry('vetmed-root-ca.cer')
    $caStream = $caEntry.Open()
    $memory = New-Object System.IO.MemoryStream
    try {
        $caStream.CopyTo($memory)
        [IO.File]::WriteAllBytes($caPath, $memory.ToArray())
    }
    finally {
        $memory.Dispose()
        $caStream.Dispose()
        $caStream = $null
    }
    $archive.Dispose()
    $archive = $null

    if ($clinic.version -ne 1 -or $clinic.hostname -cne 'vetmed.local') {
        throw 'The clinic join package version or hostname is not supported.'
    }
    $serverIp = $null
    if (![System.Net.IPAddress]::TryParse([string]$clinic.server_ip, [ref]$serverIp) -or
        $serverIp.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
        throw 'The clinic join package does not contain a valid IPv4 server address.'
    }
    $serverIp = $serverIp.ToString()
    $apiPort = [int]$clinic.api_port
    if ($apiPort -lt 1 -or $apiPort -gt 65535) {
        throw 'The clinic join package contains an invalid API port.'
    }

    # Refuse to pass as a second-device test when accidentally run on the server.
    $localAddresses = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
        Where-Object { $_.IPAddress -notlike '127.*' } |
        ForEach-Object { $_.IPAddress })
    if ($localAddresses -contains $serverIp) {
        throw "This PC owns the clinic server IP $serverIp. Run this acceptance test on a different Windows client device."
    }
    Write-Pass "The test is running on a separate Windows client; server IP $serverIp is not assigned locally."

    $caCertificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($caPath)
    $store = [System.Security.Cryptography.X509Certificates.X509Store]::new(
        [System.Security.Cryptography.X509Certificates.StoreName]::Root,
        [System.Security.Cryptography.X509Certificates.StoreLocation]::LocalMachine
    )
    try {
        $store.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadOnly)
        $trusted = $store.Certificates.Find(
            [System.Security.Cryptography.X509Certificates.X509FindType]::FindByThumbprint,
            $caCertificate.Thumbprint,
            $false
        )
        if ($trusted.Count -lt 1) {
            throw 'The clinic CA from the join package is not installed in LocalMachine\Root. Run join-clinic.ps1 first.'
        }
    }
    finally {
        $store.Close()
        $store.Dispose()
    }
    Write-Pass 'The exact clinic CA in the join package is trusted machine-wide.'

    $resolved = @([Net.Dns]::GetHostAddresses([string]$clinic.hostname) | ForEach-Object { $_.ToString() })
    if ($resolved -notcontains $serverIp) {
        throw "The clinic hostname does not resolve to the server IP. Expected $serverIp; received $($resolved -join ', ')."
    }
    Write-Pass "vetmed.local resolves to the clinic server at $serverIp."

    if (!(Test-TcpPortReachable -Address $serverIp -Port $apiPort)) {
        throw "The clinic API TCP port $apiPort is not reachable at $serverIp."
    }
    Write-Pass "The clinic API TCP port $apiPort is reachable from this client."

    $dnsHealthUrl = "https://$($clinic.hostname):$apiPort/health/ready"
    $ipHealthUrl = "https://$($serverIp):$apiPort/health/ready"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    foreach ($url in @($dnsHealthUrl, $ipHealthUrl)) {
        $health = Invoke-RestMethod -Uri $url -Method Get -TimeoutSec $TimeoutSeconds
        if ($health.status -ne 'ready' -or $health.database -ne 'reachable' -or $health.storage -ne 'writable') {
            throw "Clinic readiness check failed at $url."
        }
    }
    Write-Pass 'Trusted HTTPS and database readiness passed using both vetmed.local and the server LAN IP.'

    $publicInfoUrl = "https://$($clinic.hostname):$apiPort/api/public/clinic"
    $publicInfo = Invoke-RestMethod -Uri $publicInfoUrl -Method Get -TimeoutSec $TimeoutSeconds
    if ($publicInfo.local_first -ne $true) {
        throw 'The public clinic information endpoint did not identify the installation as local-first.'
    }
    Write-Pass 'The client can retrieve the public clinic login-screen information.'

    # Use concurrent independent HTTPS requests from this remote PC to exercise
    # multiple in-flight client connections without disabling certificate checks.
    $httpHandler = New-Object System.Net.Http.HttpClientHandler
    $httpClient = New-Object System.Net.Http.HttpClient($httpHandler)
    $httpClient.Timeout = [TimeSpan]::FromSeconds($TimeoutSeconds)
    $tasks = New-Object 'System.Collections.Generic.List[System.Threading.Tasks.Task]'
    for ($index = 0; $index -lt $ConcurrentRequests; $index++) {
        [void]$tasks.Add($httpClient.GetAsync($dnsHealthUrl))
    }
    $allRequests = [System.Threading.Tasks.Task]::WhenAll([System.Threading.Tasks.Task[]]$tasks.ToArray())
    if (!$allRequests.Wait([TimeSpan]::FromSeconds($TimeoutSeconds + 5))) {
        throw "The $ConcurrentRequests concurrent HTTPS client requests did not finish within the timeout."
    }
    for ($index = 0; $index -lt $ConcurrentRequests; $index++) {
        $response = $tasks[$index].GetAwaiter().GetResult()
        try {
            if ([int]$response.StatusCode -ne 200) {
                throw "Concurrent HTTPS request $($index + 1) returned HTTP $([int]$response.StatusCode)."
            }
            $body = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult() | ConvertFrom-Json
            if ($body.status -ne 'ready') {
                throw "Concurrent HTTPS request $($index + 1) returned a non-ready API response."
            }
        }
        finally {
            $response.Dispose()
        }
    }
    Write-Pass "$ConcurrentRequests concurrent HTTPS requests completed successfully from the separate client."

    # PostgreSQL is intentionally loopback-only; a clinic employee PC must not
    # be able to connect directly to its database port.
    if (Test-TcpPortReachable -Address $serverIp -Port 55432 -WaitMilliseconds 3000) {
        throw 'PostgreSQL port 55432 is reachable from the LAN client; direct database exposure is forbidden.'
    }
    Write-Pass 'PostgreSQL port 55432 is not reachable directly from the LAN client.'

    Write-Host ''
    Write-Host '[PASS] Separate-device Vet med LAN acceptance completed.' -ForegroundColor Green
    Write-Host "Client IPv4 addresses: $($localAddresses -join ', ')"
    Write-Host ('Clinic server: {0}:{1}' -f $serverIp, $apiPort)
    Write-Host "Concurrent HTTPS requests: $ConcurrentRequests"
    Write-Host 'No patient records or credentials were created or changed.'
}
finally {
    if ($httpClient) { $httpClient.Dispose() }
    if ($httpHandler) { $httpHandler.Dispose() }
    if ($caCertificate) { $caCertificate.Dispose() }
    if ($archive) { $archive.Dispose() }
    if ($reader) { $reader.Dispose() }
    if ($caStream) { $caStream.Dispose() }
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
