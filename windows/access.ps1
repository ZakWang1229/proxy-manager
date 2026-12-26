# Run once as administrator for the account that manages ProxyManagerBox.
param([Parameter(Mandatory=$true)][string]$AccountSid, [switch]$Revoke)
$ErrorActionPreference = 'Stop'
$sid = [Security.Principal.SecurityIdentifier]::new($AccountSid)
if ($sid.Value -notmatch '^S-1-5-21-\d+-\d+-\d+-\d+$') { throw 'Expected a user SID' }
$config = 'C:\Program Files\ProxyManagerBox\data\config.json'
$service = 'ProxyManagerBox'
$sddl = (sc.exe sdshow $service | Where-Object { $_ -match '^D:' }).Trim()
if ($LASTEXITCODE -or !$sddl) { throw 'Cannot read service permissions' }
$sd = [Security.AccessControl.RawSecurityDescriptor]::new($sddl)
$acl = $sd.DiscretionaryAcl
$found = $false
for ($i = $acl.Count - 1; $i -ge 0; $i--) {
    $ace = $acl[$i]
    if ($ace.SecurityIdentifier -eq $sid -and $ace.AceType -eq 'AccessAllowed' -and $ace.AccessMask -eq 0x30) {
        $found = $true
        if ($Revoke) { $acl.RemoveAce($i) }
    }
}
if (!$Revoke -and !$found) {
    $acl.InsertAce($acl.Count, [Security.AccessControl.CommonAce]::new('None','AccessAllowed',0x30,$sid,$false,$null))
}
$original = Get-Acl -LiteralPath $config
$fileAcl = Get-Acl -LiteralPath $config
$rule = [Security.AccessControl.FileSystemAccessRule]::new($sid,'Read,Write','Allow')
if ($Revoke) { $fileAcl.RemoveAccessRuleSpecific($rule) } else { $fileAcl.AddAccessRule($rule) }
Set-Acl -LiteralPath $config -AclObject $fileAcl
try {
    sc.exe sdset $service $sd.GetSddlForm([Security.AccessControl.AccessControlSections]::Access)
    if ($LASTEXITCODE) { throw 'Cannot update service permissions' }
} catch {
    Set-Acl -LiteralPath $config -AclObject $original
    throw
}
