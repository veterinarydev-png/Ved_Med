[CmdletBinding()]
param([string]$InterfaceAlias = '')

# Run elevated on the clinic server. The allow rule is limited to one active
# Private network adapter and the local subnet; never open it on Public networks.
$ErrorActionPreference = 'Stop'
$privateProfiles = @(Get-NetConnectionProfile -ErrorAction Stop | Where-Object { $_.NetworkCategory -eq 'Private' })
if ($privateProfiles.Count -eq 0) {
    throw 'No active Private network profile was found. Change the clinic Ethernet/Wi-Fi profile to Private in Windows Settings before enabling LAN access.'
}

$availableAliases = @($privateProfiles | ForEach-Object { $_.InterfaceAlias } | Sort-Object -Unique)
if ([string]::IsNullOrWhiteSpace($InterfaceAlias)) {
    if ($availableAliases.Count -ne 1) {
        throw "Multiple Private network adapters are active ($($availableAliases -join ', ')). Re-run with -InterfaceAlias and specify the clinic LAN adapter."
    }
    $InterfaceAlias = $availableAliases[0]
}
if ($InterfaceAlias -notin $availableAliases) {
    throw "Adapter '$InterfaceAlias' is not connected to an active Private network profile. No firewall rule was changed."
}
$adapter = Get-NetAdapter -Name $InterfaceAlias -ErrorAction Stop
if ($adapter.Status -ne 'Up') { throw "Clinic LAN adapter '$InterfaceAlias' is not Up." }

Get-NetFirewallRule -DisplayName 'Vet med API LAN HTTPS' -ErrorAction SilentlyContinue |
    Remove-NetFirewallRule -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName 'Vet med API LAN HTTPS' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 -Profile Private -InterfaceAlias $InterfaceAlias -RemoteAddress LocalSubnet | Out-Null
Write-Host "Allowed TCP/8765 only from the local subnet on Private adapter '$InterfaceAlias'." -ForegroundColor Green
Write-Host 'PostgreSQL remains loopback-only. Never port-forward TCP/8765 or the PostgreSQL port to the Internet.'
