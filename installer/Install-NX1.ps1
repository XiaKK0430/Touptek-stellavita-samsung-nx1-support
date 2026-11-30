[CmdletBinding()]
param(
    [ValidateSet('Check', 'Install', 'Status', 'Commit', 'Restore')]
    [string]$Action = 'Check',
    [string]$BoxAddress,
    [string]$User = 'pi',
    [string]$KnownHostsFile,
    [string]$IdentityFile,
    [string]$HostKeyAlias,
    [string]$ConfirmSerial,
    [string]$ConfirmCoreSha256,
    [switch]$ApproveChange,
    [string]$PackageDirectory = $PSScriptRoot
)
$ErrorActionPreference = 'Stop'

function New-NX1SshArguments {
    param([string]$BoxAddress, [string]$User, [string]$KnownHostsFile,
          [string]$IdentityFile, [string]$HostKeyAlias)
    if ($BoxAddress -notmatch '^\d{1,3}(\.\d{1,3}){3}$' -or $User -notmatch '^[a-z_][a-z0-9_-]*$') {
        throw 'Supply a literal private IPv4 address and a valid SSH user.'
    }
    $ip = [System.Net.IPAddress]::Parse($BoxAddress)
    $octets = $ip.GetAddressBytes()
    $private = $octets[0] -eq 10 -or ($octets[0] -eq 172 -and $octets[1] -ge 16 -and $octets[1] -le 31) -or
               ($octets[0] -eq 192 -and $octets[1] -eq 168)
    if (-not $private) { throw 'Only a private IPv4 destination is allowed.' }
    if (-not (Test-Path -LiteralPath $KnownHostsFile -PathType Leaf)) {
        throw 'A preverified known_hosts file is required; this tool never trusts an unknown host key.'
    }
    $known = (Resolve-Path -LiteralPath $KnownHostsFile).ProviderPath
    if ($known.Contains('"') -or $known.Contains("`n")) { throw 'Unsupported known_hosts path.' }
    $options = @(
        'StrictHostKeyChecking=yes', 'GlobalKnownHostsFile=NUL', "UserKnownHostsFile=`"$known`"",
        'HostKeyAlgorithms=ssh-ed25519', 'IdentitiesOnly=yes', 'IdentityAgent=none',
        'KbdInteractiveAuthentication=no', 'ForwardAgent=no', 'ForwardX11=no', 'ClearAllForwardings=yes',
        'ProxyCommand=none', 'ProxyJump=none', 'ControlMaster=no', 'ControlPath=none', 'ControlPersist=no',
        'PermitLocalCommand=no', 'VerifyHostKeyDNS=no', 'UpdateHostKeys=no', 'CheckHostIP=no',
        'ConnectTimeout=5', 'ConnectionAttempts=1', 'ServerAliveInterval=5', 'ServerAliveCountMax=1',
        'LogLevel=VERBOSE'
    )
    $arguments = @('-F', 'NUL', '-T')
    if ($HostKeyAlias) {
        if ($HostKeyAlias -notmatch '^[a-zA-Z0-9_.-]+$') { throw 'Invalid host key alias.' }
        $options += "HostKeyAlias=$HostKeyAlias"
    }
    if ($IdentityFile) {
        if (-not (Test-Path -LiteralPath $IdentityFile -PathType Leaf)) { throw 'SSH identity file does not exist.' }
        $arguments += @('-i', (Resolve-Path -LiteralPath $IdentityFile).ProviderPath)
        $options += @('PubkeyAcceptedAlgorithms=ssh-ed25519', 'PreferredAuthentications=publickey',
                      'PasswordAuthentication=no', 'BatchMode=yes', 'NumberOfPasswordPrompts=0')
    } else {
        $options += @('PubkeyAuthentication=no', 'PreferredAuthentications=password',
                      'PasswordAuthentication=yes', 'BatchMode=no', 'NumberOfPasswordPrompts=1')
    }
    foreach ($option in $options) { $arguments += @('-o', $option) }
    $arguments += @("$User@$BoxAddress", 'sudo -n /usr/bin/python3 -I -B -')
    return $arguments
}

function New-NX1Source {
    param([string]$Bootstrap, [hashtable]$Request)
    $json = ConvertTo-Json -InputObject $Request -Depth 30 -Compress
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
    return "import json,base64`nREQUEST=json.loads(base64.b64decode('$encoded'))`n$Bootstrap`nmain(REQUEST)`n"
}

function Invoke-NX1Package {
    param([string]$Action, [string]$BoxAddress, [string]$User, [string]$KnownHostsFile,
          [string]$IdentityFile, [string]$HostKeyAlias, [string]$ConfirmSerial,
          [string]$ConfirmCoreSha256, [bool]$ApproveChange, [string]$PackageDirectory)
    if (-not $BoxAddress -or -not $KnownHostsFile) { throw 'BoxAddress and KnownHostsFile are required.' }
    $writeAction = $Action -in @('Install', 'Commit', 'Restore')
    if ($writeAction -and (-not $ApproveChange -or $ConfirmSerial -notmatch '^[0-9a-f]+$' -or
                          $ConfirmCoreSha256 -notmatch '^[0-9a-f]{64}$')) {
        throw 'Run Check/Status first, then pass ApproveChange, ConfirmSerial and ConfirmCoreSha256.'
    }
    $package = (Resolve-Path -LiteralPath $PackageDirectory).ProviderPath
    $manifest = Get-Content -LiteralPath (Join-Path $package 'manifest42.json') -Raw -Encoding UTF8 |
                ConvertFrom-Json
    if ($manifest.format -ne 'NX1-PC42-R2') { throw 'Unknown computer package format.' }
    foreach ($entry in $manifest.files.PSObject.Properties) {
        if ($entry.Name -match '[/\\]' -or $entry.Name -in @('.', '..')) { throw 'Unexpected manifest path.' }
        $path = Join-Path $package $entry.Name
        $file = Get-Item -LiteralPath $path
        if ($file.PSIsContainer -or $file.Length -ne $entry.Value.bytes -or
            (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.Value.sha256) {
            throw "Package verification failed: $($entry.Name)"
        }
    }
    $request = @{
        action = $Action.ToLowerInvariant()
        manifest = $manifest
        payload = @{}
        confirmed_serial = $ConfirmSerial
        confirmed_core_sha256 = $ConfirmCoreSha256
    }
    if ($Action -in @('Check', 'Install')) {
        foreach ($entry in $manifest.payload.PSObject.Properties) {
            if ($entry.Name -match '[/\\]' -or $entry.Name -in @('.', '..')) { throw 'Unexpected payload path.' }
            $request.payload[$entry.Name] = [Convert]::ToBase64String(
                [IO.File]::ReadAllBytes((Join-Path $package $entry.Name)))
        }
    }
    $source = New-NX1Source -Bootstrap ([IO.File]::ReadAllText((Join-Path $package 'bootstrap42.py'))) -Request $request
    $arguments = @(New-NX1SshArguments -BoxAddress $BoxAddress -User $User -KnownHostsFile $KnownHostsFile `
                  -IdentityFile $IdentityFile -HostKeyAlias $HostKeyAlias)
    $ssh = (Get-Command 'ssh.exe' -ErrorAction Stop).Source
    $outputEncodingBefore = $OutputEncoding
    try {
        $OutputEncoding = New-Object Text.UTF8Encoding($false)
        $source | & $ssh @arguments
        $code = $LASTEXITCODE
    } finally {
        $OutputEncoding = $outputEncodingBefore
    }
    if ($code -ne 0) {
        throw "SSH/target returned $code. A reboot may interrupt the acknowledgement. Do not repeat Install; run Status."
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    Invoke-NX1Package -Action $Action -BoxAddress $BoxAddress -User $User -KnownHostsFile $KnownHostsFile `
        -IdentityFile $IdentityFile -HostKeyAlias $HostKeyAlias -ConfirmSerial $ConfirmSerial `
        -ConfirmCoreSha256 $ConfirmCoreSha256 -ApproveChange ([bool]$ApproveChange) -PackageDirectory $PackageDirectory
}
