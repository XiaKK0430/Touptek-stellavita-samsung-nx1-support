$ErrorActionPreference = 'Stop'
$entry = Join-Path (Split-Path -Parent $PSScriptRoot) 'Install-NX1.ps1'
if (-not (Test-Path -LiteralPath $entry)) { throw 'Windows entry is not implemented' }
. $entry

function Assert-Entry([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

$known = $PSCommandPath
$a = @(New-NX1SshArguments -BoxAddress '10.0.10.1' -User 'pi' -KnownHostsFile $known -IdentityFile $known)
Assert-Entry ($a -contains 'StrictHostKeyChecking=yes') 'Host keys must be checked'
Assert-Entry ($a -contains 'IdentityAgent=none') 'Agent forwarding/authentication must not be implicit'
Assert-Entry ($a -contains 'PasswordAuthentication=no') 'Explicit-key mode must not fall back to passwords'
Assert-Entry ($a -contains 'ProxyCommand=none') 'An inherited proxy must not run'
Assert-Entry (-not ($a -contains '-n')) 'SSH must receive the verified payload on stdin'
$b = @(New-NX1SshArguments -BoxAddress '10.0.10.1' -User 'pi' -KnownHostsFile $known)
Assert-Entry ($b -contains 'PasswordAuthentication=yes') 'Password mode must be available without shipping a key'
$rejected = 0
foreach ($address in @('8.8.8.8', '10.0.0.1;whoami', '-oProxyCommand=wrong')) {
    try { $null = New-NX1SshArguments -BoxAddress $address -User 'pi' -KnownHostsFile $known }
    catch { $rejected++ }
}
Assert-Entry ($rejected -eq 3) 'Unsafe/non-private destinations must be rejected'
$source = New-NX1Source -Bootstrap 'def main(request): pass' -Request @{
    action = 'check'; manifest = @{ format = 'NX1-PC42-R2' }; payload = @{}
}
Assert-Entry ($source.Contains('base64.b64decode(')) 'Request must be JSON/base64 data, not interpolated Python code'
Assert-Entry ($source.EndsWith("main(REQUEST)`n")) 'Only the narrow bootstrap entry should run'
$syntaxErrors = $null
$null = [System.Management.Automation.Language.Parser]::ParseFile($entry, [ref]$null, [ref]$syntaxErrors)
Assert-Entry ($syntaxErrors.Count -eq 0) 'PowerShell entry must parse'
Write-Output 'Windows entry: 10 assertions passed; no network calls made.'
