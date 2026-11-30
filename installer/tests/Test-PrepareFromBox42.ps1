$ErrorActionPreference = 'Stop'
$script = Join-Path (Split-Path -Parent $PSScriptRoot) 'Prepare-FromBox.ps1'
if (-not (Test-Path -LiteralPath $script)) { throw 'Prepare-FromBox.ps1 is not implemented' }
. $script

function Assert-Cond([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

$known = $PSCommandPath
$argsKey = @(New-NX1PullSshArguments -BoxAddress '10.0.10.1' -User 'pi' -KnownHostsFile $known -IdentityFile $known)
Assert-Cond ($argsKey -contains 'StrictHostKeyChecking=yes') 'Must enforce known_hosts'
Assert-Cond ($argsKey -contains 'PasswordAuthentication=no') 'Key mode must disable password fallback'
Assert-Cond ($argsKey -contains 'ProxyCommand=none') 'Must disable inherited ProxyCommand'
Assert-Cond ($argsKey[-1] -eq '/usr/bin/python3 -I -B -') 'Read-only pull must invoke isolated python3'

$argsPwd = @(New-NX1PullSshArguments -BoxAddress '192.168.1.50' -User 'pi' -KnownHostsFile $known)
Assert-Cond ($argsPwd -contains 'PasswordAuthentication=yes') 'Password mode must be supported'

$rejected = 0
foreach ($bad in @('1.1.1.1', '10.0.0.1;id', 'bad-host')) {
    try { $null = New-NX1PullSshArguments -BoxAddress $bad -User 'pi' -KnownHostsFile $known }
    catch { $rejected++ }
}
Assert-Cond ($rejected -eq 3) 'Non-private or malformed addresses must be rejected'

$syntaxErrors = $null
$null = [System.Management.Automation.Language.Parser]::ParseFile($script, [ref]$null, [ref]$syntaxErrors)
Assert-Cond ($syntaxErrors.Count -eq 0) 'Prepare-FromBox.ps1 must have zero PowerShell syntax errors'

Write-Output 'Prepare-FromBox: 7 assertions passed; no network calls made.'
