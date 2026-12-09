# Build the Vet med Tauri Windows NSIS installer.
# Run from any working directory; API host is injected into both Vite and Tauri CSP.
[CmdletBinding()]
param(
    [ValidateNotNullOrEmpty()]
    [string]$ApiBaseUrl = 'https://vetmed.local:8765',
    [string]$Registry = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Root = Split-Path -Parent $PSScriptRoot
$Desktop = Join-Path $Root 'apps\desktop'
$TauriConfig = Join-Path $Desktop 'src-tauri\tauri.conf.json'
$CargoManifest = Join-Path $Desktop 'src-tauri\Cargo.toml'
$CargoLock = Join-Path $Desktop 'src-tauri\Cargo.lock'
$Output = Join-Path $Desktop 'src-tauri\target\release\bundle\nsis'
$PackageJson = Join-Path $Desktop 'package.json'
if (!(Test-Path $PackageJson)) { throw "Desktop package metadata not found: $PackageJson" }
$PackageMetadata = Get-Content $PackageJson -Raw | ConvertFrom-Json
$AppVersion = [string]$PackageMetadata.version
if ([string]::IsNullOrWhiteSpace($AppVersion)) { throw 'Desktop package version is empty; refusing to create a misleading release manifest.' }
$TempConfig = Join-Path ([IO.Path]::GetTempPath()) ("vetmed-tauri-build-{0}.json" -f [guid]::NewGuid().ToString('N'))

function Require-Command([string]$Name, [string]$Hint) {
    if (!(Get-Command $Name -ErrorAction SilentlyContinue)) { throw "$Name is missing. $Hint" }
}

function Invoke-Native([string]$Name, [string[]]$Arguments, [string]$FailureMessage) {
    & $Name @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$FailureMessage (exit code $LASTEXITCODE)." }
}

function Import-VsDevEnvironment {
    $Vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (!(Test-Path $Vswhere)) { return $false }
    $VsPath = (& $Vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2>$null | Select-Object -First 1)
    if (!$VsPath) { return $false }
    $VsDevCmd = Join-Path $VsPath 'Common7\Tools\VsDevCmd.bat'
    if (!(Test-Path $VsDevCmd)) { return $false }
    $Lines = & $env:ComSpec /d /s /c "`"$VsDevCmd`" -no_logo -arch=x64 -host_arch=x64 && set"
    if ($LASTEXITCODE -ne 0) { throw 'Visual Studio developer environment could not be initialized.' }
    foreach ($Line in $Lines) {
        $Index = $Line.IndexOf('=')
        if ($Index -gt 0) {
            [Environment]::SetEnvironmentVariable($Line.Substring(0, $Index), $Line.Substring($Index + 1), 'Process')
        }
    }
    return $true
}

if ($env:OS -ne 'Windows_NT') { throw 'This installer must be built on Windows 10/11 x64.' }
if (!(Test-Path $TauriConfig)) { throw "Tauri configuration not found: $TauriConfig" }
if (!(Test-Path $CargoManifest)) { throw "Rust dependency manifest not found: $CargoManifest" }
if (!(Test-Path $CargoLock)) { throw "Cargo.lock is missing. Run the 'Generate desktop Rust lockfile' workflow for this branch before building a release installer." }
Require-Command 'node' 'Install Node.js 22.x.'
Require-Command 'npm' 'Install npm 10.x with Node.js 22.'
Require-Command 'cargo' 'Install Rust stable with the x86_64-pc-windows-msvc target.'

try { $ApiUri = [uri]$ApiBaseUrl } catch { throw "Invalid API URL: $ApiBaseUrl" }
if (!$ApiUri.IsAbsoluteUri -or $ApiUri.Scheme -notin @('http', 'https')) {
    throw 'ApiBaseUrl must be an absolute HTTP(S) origin, for example https://vetmed.local:8765.'
}
if ($ApiUri.Scheme -eq 'http' -and !$ApiUri.IsLoopback) {
    throw 'Remote clinic API endpoints must use HTTPS. Plain HTTP is permitted only for loopback development.'
}
if ($ApiUri.UserInfo -or $ApiUri.Query -or $ApiUri.Fragment -or $ApiUri.AbsolutePath -ne '/') {
    throw 'ApiBaseUrl must contain only scheme, hostname and optional port; paths, credentials, queries and fragments are not accepted.'
}
$ApiOrigin = $ApiUri.GetLeftPart([UriPartial]::Authority)

$NodeVersion = [version]((& node -p 'process.versions.node').ToString().Trim())
$NpmVersion = [version]((& npm --version).ToString().Trim())
if ($NodeVersion -lt [version]'20.19.0' -or $NodeVersion -ge [version]'23.0.0') {
    throw "Unsupported Node.js $NodeVersion. Vet med requires Node.js >=20.19 and <23 (recommended: 22.x)."
}
if ($NpmVersion -lt [version]'10.0.0' -or $NpmVersion -ge [version]'11.0.0') {
    throw "Unsupported npm $NpmVersion. Vet med requires npm >=10 and <11."
}

$RustHost = (& rustc -vV 2>$null | Where-Object { $_ -like 'host:*' } | Select-Object -First 1)
if (!$RustHost -or $RustHost -notmatch 'x86_64-pc-windows-msvc') {
    throw 'Rust must use the x86_64-pc-windows-msvc host toolchain. Run: rustup default stable-x86_64-pc-windows-msvc'
}
if (!(Get-Command 'cl' -ErrorAction SilentlyContinue)) { [void](Import-VsDevEnvironment) }
if (!(Get-Command 'cl' -ErrorAction SilentlyContinue)) {
    throw 'MSVC cl.exe is unavailable. Install Microsoft C++ Build Tools with the C++ build-tools workload, then open a Visual Studio Developer PowerShell.'
}

Write-Host 'Validating the committed Rust dependency lockfile...' -ForegroundColor Cyan
& cargo metadata --locked --manifest-path $CargoManifest --format-version 1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw 'Cargo dependency metadata does not match the committed Cargo.lock. Regenerate and review the Rust lockfile before building.'
}

# Create a narrow CSP override for the exact API origin used in this build.
# The static default only permits vetmed.local and localhost; without this merge
# a custom LAN hostname/IP would be rejected by the desktop WebView.
$csp = "default-src 'self'; frame-src 'self' blob:; connect-src ipc: http://ipc.localhost https://ipc.localhost http://127.0.0.1:8765 $ApiOrigin; img-src 'self' asset: http://asset.localhost data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:"
$Override = @{ app = @{ security = @{ csp = $csp } } }
$OverrideJson = $Override | ConvertTo-Json -Depth 20 -Compress
[IO.File]::WriteAllText($TempConfig, $OverrideJson, (New-Object System.Text.UTF8Encoding($false)))

$env:VITE_API_BASE_URL = $ApiOrigin
Write-Host "Building Vet med for API origin: $ApiOrigin" -ForegroundColor Cyan

Push-Location $Desktop
try {
    $InstallScript = Join-Path $PSScriptRoot 'install-desktop-deps.ps1'
    if ($Registry) { & $InstallScript -Registry $Registry }
    else { & $InstallScript }

    if (!(Test-Path 'package-lock.json')) { throw 'Dependency step did not produce package-lock.json.' }
    if (!(Test-Path 'dist\index.html')) { throw 'Vite did not produce dist/index.html.' }

    # Bundle the local API, migrations, TLS and setup scripts into the NSIS package.
    $PrepareServerBundle = Join-Path $PSScriptRoot 'prepare-server-bundle.ps1'
    if (!(Test-Path $PrepareServerBundle)) { throw "Server bundle preparation script is missing: $PrepareServerBundle" }
    & $PrepareServerBundle
    if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the self-contained local server payload for the NSIS installer.' }

    Invoke-Native 'npm' @('run', 'tauri', '--', 'build', '--bundles', 'nsis', '--config', $TempConfig) 'Tauri Windows build failed'

    $Installers = @(Get-ChildItem $Output -Filter '*.exe' -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)
    if (!$Installers -or $Installers[0].Length -lt 1MB) { throw "No valid NSIS installer was produced under $Output" }
    $Installer = $Installers[0]
    $Hash = (Get-FileHash -Path $Installer.FullName -Algorithm SHA256).Hash
    $Manifest = @(
        'Product: Vet med',
        "Version: $AppVersion",
        "Built (local): $([DateTimeOffset]::Now.ToString('o'))",
        "API origin: $ApiOrigin",
        "Node.js: $NodeVersion",
        "npm: $NpmVersion",
        "Rust: $RustHost",
        "Installer: $($Installer.Name)",
        "SHA256: $Hash",
        'Code signing: not configured; verify the SHA-256 before distribution.'
    )
    $Manifest | Set-Content -Path (Join-Path $Output 'Vet-med-release-manifest.txt') -Encoding UTF8

    Write-Host "`n[OK] Installer: $($Installer.FullName)" -ForegroundColor Green
    Write-Host "[SHA256] $Hash" -ForegroundColor Green
    Write-Host "[MANIFEST] $(Join-Path $Output 'Vet-med-release-manifest.txt')" -ForegroundColor Green
}
finally {
    Pop-Location
    Remove-Item $TempConfig -Force -ErrorAction SilentlyContinue
}
