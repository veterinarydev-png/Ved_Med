Set-StrictMode -Version Latest

function Get-VetMedCertificateStoreFailureDetails {
    param(
        [Parameter(Mandatory = $true)]
        [System.Exception]$Exception,
        [Parameter(Mandatory = $true)]
        [string]$Action,
        [Parameter(Mandatory = $true)]
        [string]$Identity,
        [Parameter(Mandatory = $true)]
        [bool]$ElevatedAdministrator
    )

    $failure = $Exception.GetBaseException()
    $hresult = $failure.HResult.ToString('X8')
    return "Action='$Action'; Identity='$Identity'; ElevatedAdministrator='$ElevatedAdministrator'; ExceptionType='$($failure.GetType().FullName)'; HRESULT=0x$hresult; Message='$($failure.Message)'"
}

function Install-VetMedRootCertificate {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)]
        [ValidateNotNullOrEmpty()]
        [string]$CertificatePath,
        [Parameter(Mandatory = $true)]
        [ValidateNotNullOrEmpty()]
        [string]$ExpectedThumbprint
    )

    $certificate = $null
    $machineStore = $null
    $identity = $null
    $identityName = 'Unknown'
    $isAdministrator = $false

    try {
        $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
        $identityName = $identity.Name
        $principal = New-Object System.Security.Principal.WindowsPrincipal($identity)
        $isAdministrator = $principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)

        if (!$isAdministrator) {
            throw "Installing the clinic CA in LocalMachine\Root requires an elevated Administrator token. Identity='$identityName'; USERPROFILE='$env:USERPROFILE'."
        }
        if (!(Test-Path -LiteralPath $CertificatePath -PathType Leaf)) {
            throw "The clinic CA certificate file does not exist: $CertificatePath"
        }

        $normalizedThumbprint = ($ExpectedThumbprint -replace '\s', '').ToUpperInvariant()
        if ($normalizedThumbprint -notmatch '^[0-9A-F]{40}$') {
            throw 'The expected clinic CA SHA-1 thumbprint is not a valid 40-character hexadecimal value.'
        }

        $resolvedCertificatePath = (Resolve-Path -LiteralPath $CertificatePath -ErrorAction Stop).Path
        $certificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($resolvedCertificatePath)
        if (($certificate.Thumbprint -replace '\s', '').ToUpperInvariant() -cne $normalizedThumbprint) {
            throw "The clinic CA file thumbprint does not match the expected value. Expected='$normalizedThumbprint'; actual='$($certificate.Thumbprint)'."
        }

        if ($certificate.Subject -cne $certificate.Issuer) {
            throw 'The clinic root certificate is not self-issued.'
        }

        $basicConstraints = $certificate.Extensions |
            Where-Object { $_.Oid.Value -eq '2.5.29.19' } |
            Select-Object -First 1
        if (!$basicConstraints -or
            -not ([System.Security.Cryptography.X509Certificates.X509BasicConstraintsExtension]$basicConstraints).CertificateAuthority) {
            throw 'The clinic root certificate is not marked as a certificate authority.'
        }

        $keyUsage = $certificate.Extensions |
            Where-Object { $_.Oid.Value -eq '2.5.29.15' } |
            Select-Object -First 1
        if (!$keyUsage -or
            (($keyUsage.KeyUsages -band [System.Security.Cryptography.X509Certificates.X509KeyUsageFlags]::KeyCertSign) -ne
                [System.Security.Cryptography.X509Certificates.X509KeyUsageFlags]::KeyCertSign)) {
            throw 'The clinic root certificate does not allow certificate signing.'
        }

        $utcNow = [DateTime]::UtcNow
        if ($certificate.NotBefore.ToUniversalTime() -gt $utcNow -or
            $certificate.NotAfter.ToUniversalTime() -le $utcNow) {
            throw 'The clinic root certificate is not currently within its validity period.'
        }

        $expectedRawData = [Convert]::ToBase64String($certificate.RawData)
        $machineStore = [System.Security.Cryptography.X509Certificates.X509Store]::new(
            [System.Security.Cryptography.X509Certificates.StoreName]::Root,
            [System.Security.Cryptography.X509Certificates.StoreLocation]::LocalMachine
        )

        try {
            $machineStore.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadWrite)
        }
        catch {
            $details = Get-VetMedCertificateStoreFailureDetails -Exception $_.Exception -Action 'Open LocalMachine\Root for read/write' -Identity $identityName -ElevatedAdministrator $isAdministrator
            throw "Windows denied write access to the machine-wide trusted root store. $details"
        }

        $matchingThumbprints = $machineStore.Certificates.Find(
            [System.Security.Cryptography.X509Certificates.X509FindType]::FindByThumbprint,
            $normalizedThumbprint,
            $false
        )
        $exactMatches = @($matchingThumbprints | Where-Object {
            [Convert]::ToBase64String($_.RawData) -ceq $expectedRawData
        })

        if ($matchingThumbprints.Count -gt 0 -and $exactMatches.Count -eq 0) {
            throw "A different certificate already exists in LocalMachine\Root with the same SHA-1 thumbprint '$normalizedThumbprint'. Refusing to overwrite or remove it."
        }

        $wasAdded = $exactMatches.Count -eq 0
        if ($wasAdded) {
            try {
                $machineStore.Add($certificate)
            }
            catch {
                $details = Get-VetMedCertificateStoreFailureDetails -Exception $_.Exception -Action 'Add clinic CA to LocalMachine\Root' -Identity $identityName -ElevatedAdministrator $isAdministrator
                throw "Windows rejected the clinic CA import. $details"
            }
        }

        $machineStore.Close()
        try {
            $machineStore.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadOnly)
        }
        catch {
            $details = Get-VetMedCertificateStoreFailureDetails -Exception $_.Exception -Action 'Reopen LocalMachine\Root for post-install verification' -Identity $identityName -ElevatedAdministrator $isAdministrator
            throw "Windows could not reopen the machine-wide trusted root store for verification. $details"
        }

        $verifiedThumbprints = $machineStore.Certificates.Find(
            [System.Security.Cryptography.X509Certificates.X509FindType]::FindByThumbprint,
            $normalizedThumbprint,
            $false
        )
        $verifiedExactMatches = @($verifiedThumbprints | Where-Object {
            [Convert]::ToBase64String($_.RawData) -ceq $expectedRawData
        })
        if ($verifiedExactMatches.Count -lt 1) {
            throw "Windows did not confirm the exact clinic CA certificate in LocalMachine\Root after import. Thumbprint='$normalizedThumbprint'; identity='$identityName'."
        }

        $state = if ($wasAdded) { 'imported and verified' } else { 'already present and verified' }
        Write-Host "[Vet med] Clinic CA $state in LocalMachine\Root for all Windows users (thumbprint $normalizedThumbprint)." -ForegroundColor Green
        return $true
    }
    finally {
        if ($machineStore) {
            try { $machineStore.Close() } catch {}
            try { $machineStore.Dispose() } catch {}
        }
        if ($certificate) {
            $certificate.Dispose()
        }
        if ($identity) {
            $identity.Dispose()
        }
    }
}

Export-ModuleMember -Function Install-VetMedRootCertificate
