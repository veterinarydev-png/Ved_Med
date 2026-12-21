#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$ApiBaseUrl = 'https://vetmed.local:8765',
    [string]$Registry = '',
    [switch]$SkipPrerequisites,
    [switch]$OpenOutput
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BuildScript = Join-Path $Root 'scripts\build-desktop-windows.ps1'
$Desktop = Join-Path $Root 'apps\desktop'
$Output = Join-Path $Desktop 'src-tauri\target\release\bundle\nsis'

function Has-Command([string]$Name) {
    return ($null -ne (Get-Command $Name -ErrorAction SilentlyContinue))
}

function Refresh-Path {
    $Machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $User = [Environment]::GetEnvironmentVariable('Path', 'User')
    $NodePath = Join-Path $env:ProgramFiles 'nodejs'
    $CargoPath = Join-Path $env:USERPROFILE '.cargo\bin'
    $Candidates = @($NodePath, $CargoPath, $Machine, $User, $env:Path) |
        Where-Object { $_ } | ForEach-Object { $_ -split ';' } |
        ForEach-Object { $_.Trim() } | Where-Object { $_ -and (Test-Path $_) }
    $Unique = New-Object 'System.Collections.Generic.List[string]'
    foreach ($PathItem in $Candidates) {
        if (!($Unique | Where-Object { $_.Equals($PathItem, [StringComparison]::OrdinalIgnoreCase) } | Select-Object -First 1)) {
            $Unique.Add($PathItem)
        }
    }
    $env:Path = $Unique -join ';'
}

function Install-WingetPackage([string]$Id, [string]$Name, [string]$Override = '') {
    if (!(Has-Command 'winget')) { throw "winget is missing. Install Microsoft's App Installer, then rerun to install $Name." }
    Write-Host "[Vet med] Installing $Name through winget..." -ForegroundColor Cyan
    $WingetArguments = @('install', '--id', $Id, '--exact', '--accept-source-agreements', '--accept-package-agreements', '--silent')
    if ($Override) { $WingetArguments += @('--override', $Override) }
    & winget @WingetArguments
    if ($LASTEXITCODE -ne 0) { throw "winget could not install $Name (exit code $LASTEXITCODE). Install it manually and rerun." }
    Refresh-Path
}

function Test-WebView2Runtime {
    $Roots = @(
        (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\EdgeWebView\Application'),
        (Join-Path $env:ProgramFiles 'Microsoft\EdgeWebView\Application'),
        (Join-Path $env:LOCALAPPDATA 'Microsoft\EdgeWebView\Application')
    )
    foreach ($RootPath in $Roots) {
        if (Test-Path $RootPath) {
            $Runtime = Get-ChildItem $RootPath -Directory -ErrorAction SilentlyContinue |
                Where-Object { Test-Path (Join-Path $_.FullName 'msedgewebview2.exe') } | Select-Object -First 1
            if ($Runtime) { return $true }
        }
    }
    return $false
}

function Install-WebView2IfMissing {
    if (Test-WebView2Runtime) { Write-Host '[Vet med] WebView2 Runtime detected.' -ForegroundColor Green; return }
    Write-Host '[Vet med] WebView2 Runtime missing; downloading the official Microsoft Evergreen Bootstrapper...' -ForegroundColor Cyan
    $Bootstrapper = Join-Path $env:TEMP ("MicrosoftEdgeWebView2Setup-" + [guid]::NewGuid().ToString('N') + '.exe')
    try {
        Invoke-WebRequest -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $Bootstrapper -UseBasicParsing
        if (!(Test-Path -LiteralPath $Bootstrapper -PathType Leaf) -or (Get-Item -LiteralPath $Bootstrapper).Length -lt 1MB) {
            throw 'The downloaded Microsoft WebView2 bootstrapper is missing or unexpectedly small.'
        }
        $Signature = Get-AuthenticodeSignature -FilePath $Bootstrapper
        $SignerSubject = if ($Signature.SignerCertificate) { [string]$Signature.SignerCertificate.Subject } else { '' }
        if ($Signature.Status -ne 'Valid' -or !$SignerSubject -or $SignerSubject -notmatch '(?i)CN\s*=\s*Microsoft Corporation') {
            throw "The WebView2 bootstrapper did not pass Microsoft Authenticode publisher validation (status: $($Signature.Status); signer: $SignerSubject)."
        }
        $Process = Start-Process -FilePath $Bootstrapper -ArgumentList @('/silent', '/install') -Wait -PassThru
        if ($Process.ExitCode -notin @(0, 3010)) { throw "WebView2 setup failed with exit code $($Process.ExitCode)." }
        if (!(Test-WebView2Runtime)) { throw 'WebView2 bootstrapper finished, but the runtime was not detected. Install the Microsoft Evergreen WebView2 Runtime manually.' }
    } finally {
        if (Test-Path -LiteralPath $Bootstrapper -PathType Leaf) {
            Remove-Item -LiteralPath $Bootstrapper -Force -ErrorAction SilentlyContinue
        }
    }
}

function Import-VsDevEnvironment {
    $Vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (!(Test-Path $Vswhere)) { return $false }
    $VsPath = (& $Vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2>$null | Select-Object -First 1)
    if (!$VsPath) {
        $ExistingVsPath = (& $Vswhere -latest -products '*' -property installationPath 2>$null | Select-Object -First 1)
        $VsInstaller = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vs_installer.exe'
        if ($ExistingVsPath -and (Test-Path $VsInstaller)) {
            Write-Host '[Vet med] Adding the missing Visual C++ workload to the existing Visual Studio installation...' -ForegroundColor Yellow
            & $VsInstaller modify --installPath $ExistingVsPath --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --quiet --wait --norestart
            if ($LASTEXITCODE -ne 0) { throw 'Could not add the Visual C++ workload to the existing Visual Studio installation.' }
            $VsPath = (& $Vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2>$null | Select-Object -First 1)
        }
    }
    if (!$VsPath) { return $false }
    $VsDevCmd = Join-Path $VsPath 'Common7\Tools\VsDevCmd.bat'
    if (!(Test-Path $VsDevCmd)) { return $false }
    $Cmd = $env:ComSpec
    $Lines = & $Cmd /d /s /c "`"$VsDevCmd`" -no_logo -arch=x64 -host_arch=x64 && set"
    if ($LASTEXITCODE -ne 0) { throw 'Visual Studio developer environment could not be initialized.' }
    foreach ($Line in $Lines) {
        $Index = $Line.IndexOf('=')
        if ($Index -gt 0) {
            $Key = $Line.Substring(0, $Index)
            $Value = $Line.Substring($Index + 1)
            [Environment]::SetEnvironmentVariable($Key, $Value, 'Process')
        }
    }
    return $true
}

if ($env:OS -ne 'Windows_NT') { throw 'Vet med Windows installer must be built on Windows 10/11 x64.' }
if (!(Test-Path $BuildScript) -or !(Test-Path (Join-Path $Desktop 'package.json'))) { throw 'Vet med source files are incomplete. Extract the complete source ZIP first.' }

if (!$SkipPrerequisites) {
    if (!(Has-Command 'winget')) { throw 'winget is required for automatic prerequisites. Install Microsoft App Installer or rerun with -SkipPrerequisites after installing the prerequisites manually.' }

    $NeedNode22 = $true
    if (Has-Command 'node') {
        try {
            $DetectedNode = [version]((& node -p 'process.versions.node').ToString().Trim())
            $NeedNode22 = ($DetectedNode -lt [version]'20.19.0' -or $DetectedNode -ge [version]'23.0.0')
        } catch { $NeedNode22 = $true }
    }
    if ($NeedNode22) { Install-WingetPackage 'OpenJS.NodeJS.22' 'Node.js 22.x' }

    if (!(Has-Command 'cargo') -or !(Has-Command 'rustup')) {
        Install-WingetPackage 'Rustlang.Rustup' 'Rust stable / Cargo'
    }

    if (!(Import-VsDevEnvironment)) {
        Write-Host '[Vet med] Visual C++ Build Tools not detected; installing the C++ build-tools workload. This is a large developer prerequisite.' -ForegroundColor Yellow
        Install-WingetPackage 'Microsoft.VisualStudio.2022.BuildTools' 'Microsoft C++ Build Tools' '--wait --quiet --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended'
        if (!(Import-VsDevEnvironment)) { throw 'Visual C++ Build Tools installation completed but the MSVC environment is still unavailable. Restart Windows and rerun this script.' }
    }
    Install-WebView2IfMissing
}
else {
    [void](Import-VsDevEnvironment)
}

Refresh-Path
if (!(Has-Command 'node') -or !(Has-Command 'npm')) { throw 'Node.js/npm are unavailable. Install Node.js 22.x, reopen PowerShell, and rerun.' }
if (!(Has-Command 'cargo') -or !(Has-Command 'rustup')) { throw 'Rust/Cargo are unavailable. Install Rust stable and reopen PowerShell.' }
if (!(Has-Command 'cl')) { throw 'MSVC compiler cl.exe is unavailable. Install Microsoft C++ Build Tools with the C++ build-tools workload, then restart PowerShell.' }

$NodeVersion = [version]((& node -p 'process.versions.node').ToString().Trim())
$NpmVersion = [version]((& npm --version).ToString().Trim())
if ($NodeVersion -lt [version]'20.19.0' -or $NodeVersion -ge [version]'23.0.0') { throw "Unsupported Node.js $NodeVersion. Required: >=20.19 and <23 (Node 22.x)." }
if ($NpmVersion -lt [version]'10.0.0' -or $NpmVersion -ge [version]'11.0.0') { throw "Unsupported npm $NpmVersion. Required: >=10 and <11." }

Write-Host '[Vet med] Selecting Rust MSVC toolchain...' -ForegroundColor Cyan
& rustup toolchain install stable-x86_64-pc-windows-msvc
if ($LASTEXITCODE -ne 0) { throw 'Rust stable MSVC toolchain installation failed.' }
& rustup default stable-x86_64-pc-windows-msvc
if ($LASTEXITCODE -ne 0) { throw 'Could not select the Rust MSVC toolchain.' }
& rustup target add x86_64-pc-windows-msvc
if ($LASTEXITCODE -ne 0) { throw 'Could not add the x86_64-pc-windows-msvc Rust target.' }

Write-Host '[Vet med] Building the Windows desktop installer...' -ForegroundColor Cyan
if ($Registry) { & $BuildScript -ApiBaseUrl $ApiBaseUrl -Registry $Registry }
else { & $BuildScript -ApiBaseUrl $ApiBaseUrl }

$Installers = @(Get-ChildItem $Output -Filter '*.exe' -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)
if (!$Installers) { throw "Build finished without an EXE in $Output" }
Write-Host "`n[READY] Vet med desktop installer(s):" -ForegroundColor Green
$Installers | ForEach-Object { Write-Host "  $($_.FullName)" -ForegroundColor Green }
if ($OpenOutput) { Start-Process explorer.exe $Output }
