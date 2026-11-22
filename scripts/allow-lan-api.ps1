# Run in an elevated PowerShell window on the clinic server.
$ErrorActionPreference = 'Stop'
Get-NetFirewallRule -DisplayName 'Vet med API LAN HTTPS' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName 'Vet med API LAN HTTPS' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 -Profile Private -RemoteAddress LocalSubnet
Write-Host 'Allowed TCP/8765 only from the local subnet on the Private network profile.'
