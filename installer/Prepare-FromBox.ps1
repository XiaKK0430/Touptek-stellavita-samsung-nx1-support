<#
.SYNOPSIS
Pulls your own box's stock as_core, /etc/init.d/as, and stock camlibs over
authorized SSH, patches them locally, and builds a verified installer\dist folder.
#>
[CmdletBinding()]
param(
    [string]$BoxAddress,
    [string]$User = 'pi',
    [string]$KnownHostsFile,
    [string]$IdentityFile,
    [string]$HostKeyAlias,
    [string]$DriversDir = (Join-Path $PSScriptRoot 'drivers'),
    [string]$WorkDir = (Join-Path $PSScriptRoot 'work-stock'),
    [string]$OutputDir = (Join-Path $PSScriptRoot 'dist')
)
$ErrorActionPreference = 'Stop'

function New-NX1PullSshArguments {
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
        throw 'A preverified known_hosts file is required.'
    }
    $known = (Resolve-Path -LiteralPath $KnownHostsFile).ProviderPath
    if ($known.Contains('"') -or $known.Contains("`n")) { throw 'Unsupported known_hosts path.' }
    $options = @(
        'StrictHostKeyChecking=yes', 'GlobalKnownHostsFile=NUL', "UserKnownHostsFile=`"$known`"",
        'HostKeyAlgorithms=ssh-ed25519', 'IdentitiesOnly=yes', 'IdentityAgent=none',
        'KbdInteractiveAuthentication=no', 'ForwardAgent=no', 'ForwardX11=no', 'ClearAllForwardings=yes',
        'ProxyCommand=none', 'ProxyJump=none', 'ControlMaster=no', 'ControlPath=none', 'ControlPersist=no',
        'PermitLocalCommand=no', 'VerifyHostKeyDNS=no', 'UpdateHostKeys=no', 'CheckHostIP=no',
        'ConnectTimeout=5', 'ConnectionAttempts=1', 'ServerAliveInterval=5', 'ServerAliveCountMax=1'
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
    $arguments += @("$User@$BoxAddress", '/usr/bin/python3 -I -B -')
    return $arguments
}

function Find-LocalPython {
    foreach ($candidate in @('python', 'python3')) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($cmd) { return @($cmd.Source) }
    }
    $py = Get-Command 'py' -ErrorAction SilentlyContinue
    if ($py) { return @($py.Source, '-3') }
    throw 'Python 3 is required on Windows to patch as_core and assemble the local bundle.'
}

function Invoke-NX1PrepareFromBox {
    param([string]$BoxAddress, [string]$User, [string]$KnownHostsFile,
          [string]$IdentityFile, [string]$HostKeyAlias, [string]$DriversDir,
          [string]$WorkDir, [string]$OutputDir)
    if (-not $BoxAddress -or -not $KnownHostsFile) {
        throw 'BoxAddress and KnownHostsFile are required.'
    }
    $drivers = (Resolve-Path -LiteralPath $DriversDir).ProviderPath
    foreach ($req in @('ptp2-nx1.so', 'nx1-only.so', 'stock-ptp.so')) {
        if (-not (Test-Path -LiteralPath (Join-Path $drivers $req) -PathType Leaf)) {
            throw "Missing required open-source driver in ${drivers}: $req"
        }
    }
    $pyCmd = @(Find-LocalPython)
    $ssh = (Get-Command 'ssh.exe' -ErrorAction Stop).Source
    $sshArgs = @(New-NX1PullSshArguments -BoxAddress $BoxAddress -User $User `
        -KnownHostsFile $KnownHostsFile -IdentityFile $IdentityFile -HostKeyAlias $HostKeyAlias)

    $remoteScript = @'
import base64, gzip, io, json, tarfile
from pathlib import Path

camlibs = Path('/usr/local/lib/arm-linux-gnueabihf/libgphoto2/2.5.32.1')
items = [
    ('as_core', Path('/usr/local/astrostation/bin/as_core')),
    ('as', Path('/etc/init.d/as')),
]
for p in sorted(camlibs.glob('*.so')):
    if p.name != 'ptp2.so' and p.is_file() and not p.is_symlink():
        items.append(('camlibs/' + p.name, p))

buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode='w:gz') as tar:
    for arcname, src in items:
        data = src.read_bytes()
        info = tarfile.TarInfo(arcname)
        info.size = len(data)
        info.mode = 0o644
        tar.addfile(info, io.BytesIO(data))
print(base64.b64encode(buf.getvalue()).decode('ascii'))
'@

    Write-Host "Pulling stock files from $User@$BoxAddress (read-only)..."
    $encBefore = $OutputEncoding
    try {
        $OutputEncoding = New-Object Text.UTF8Encoding($false)
        $b64Lines = $remoteScript | & $ssh @sshArgs
        $code = $LASTEXITCODE
    } finally {
        $OutputEncoding = $encBefore
    }
    if ($code -ne 0) {
        throw "SSH read-only pull failed with exit code $code."
    }
    $b64 = ($b64Lines -join '').Trim()
    if (-not $b64) { throw 'Empty response from box while pulling stock files.' }

    if (Test-Path -LiteralPath $WorkDir) { Remove-Item -LiteralPath $WorkDir -Recurse -Force }
    New-Item -ItemType Directory -Path $WorkDir -Force | Out-Null
    $tgzPath = Join-Path $WorkDir 'stock-pull.tar.gz'
    [IO.File]::WriteAllBytes($tgzPath, [Convert]::FromBase64String($b64))

    $extractCode = @'
import sys, tarfile
from pathlib import Path
tgz, dst = Path(sys.argv[1]), Path(sys.argv[2])
with tarfile.open(tgz, 'r:gz') as t:
    for m in t.getmembers():
        assert m.isfile() and not m.issym() and not m.islnk()
        rel = Path(m.name)
        assert not rel.is_absolute() and '..' not in rel.parts
        out = dst / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(t.extractfile(m).read())
'@
    $pyExe = $pyCmd[0]
    $pyBase = if ($pyCmd.Length -gt 1) { $pyCmd[1..($pyCmd.Length - 1)] } else { @() }
    & $pyExe @pyBase -B -c $extractCode $tgzPath $WorkDir
    if ($LASTEXITCODE -ne 0) { throw 'Failed to extract pulled stock files.' }
    Remove-Item -LiteralPath $tgzPath -Force

    $prepareScript = Join-Path $PSScriptRoot 'prepare_bundle.py'
    & $pyExe @pyBase -B $prepareScript `
        --stock-core (Join-Path $WorkDir 'as_core') `
        --stock-init (Join-Path $WorkDir 'as') `
        --drivers-dir $drivers `
        --stock-camlibs (Join-Path $WorkDir 'camlibs') `
        --output $OutputDir
    if ($LASTEXITCODE -ne 0) { throw 'prepare_bundle.py failed. Verify your box matches supported 2.0.36 old2036/new2036.' }

    Write-Host ''
    Write-Host "Local install bundle ready at: $OutputDir"
    Write-Host "Next step: cd `"$OutputDir`" and run .\Install-NX1.ps1 -Action Check ..."
}

if ($MyInvocation.InvocationName -ne '.') {
    Invoke-NX1PrepareFromBox -BoxAddress $BoxAddress -User $User -KnownHostsFile $KnownHostsFile `
        -IdentityFile $IdentityFile -HostKeyAlias $HostKeyAlias -DriversDir $DriversDir `
        -WorkDir $WorkDir -OutputDir $OutputDir
}
