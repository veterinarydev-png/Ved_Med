param([string]$EnvFile = 'apps/server/.env')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$EnvPath = Join-Path $Root $EnvFile
if (!(Test-Path $EnvPath)) { throw "Missing $EnvPath. Copy .env.example to apps/server/.env and set secrets." }
Get-Content $EnvPath | ForEach-Object {
  $line = $_.Trim()
  if ($line -and !$line.StartsWith('#') -and $line.Contains('=')) {
    $pair = $line -split '=', 2
    $name = $pair[0].Trim()
    $value = $pair[1].Trim()
    if (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'"))) { $value = $value.Substring(1, $value.Length - 2) }
    [Environment]::SetEnvironmentVariable($name, $value, 'Process')
  }
}
$ServerRoot = Join-Path $Root 'apps\server'
if ($env:VETMED_DATA_DIR -and ![IO.Path]::IsPathRooted($env:VETMED_DATA_DIR)) {
  $env:VETMED_DATA_DIR = Join-Path $ServerRoot $env:VETMED_DATA_DIR
}
if ($env:VETMED_BACKUP_DIR -and ![IO.Path]::IsPathRooted($env:VETMED_BACKUP_DIR)) {
  $env:VETMED_BACKUP_DIR = Join-Path $ServerRoot $env:VETMED_BACKUP_DIR
}
