param([ValidateSet('start','stop','restart','apply','check')][string]$Operation,[string]$Source)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$service='ProxyManagerBox'
switch ($Operation) {
 'start' {Start-Service $service;exit 0}
 'stop' {Stop-Service $service;exit 0}
 'restart' {Restart-Service $service;exit 0}
}
Copy-Item -LiteralPath $Source -Destination data\next.json -Force
& .\sing-box.exe check -D "$PSScriptRoot\data" -c "$PSScriptRoot\data\next.json" *> logs\validation.log
if($LASTEXITCODE -ne 0){exit 2}
if($Operation -eq 'check'){Remove-Item -LiteralPath data\next.json;exit 0}
$dir="$PSScriptRoot\data"
if((Get-FileHash data\config.json).Hash -eq (Get-FileHash data\next.json).Hash){Remove-Item -LiteralPath data\next.json;exit 0}
[IO.File]::Replace("$dir\next.json","$dir\config.json","$dir\previous.json")
try {
 Restart-Service $service
 Start-Sleep 3
 $owner=(Get-Process sing-box | Where-Object Path -eq "$PSScriptRoot\sing-box.exe").Id
 if(!$owner){throw 'Service failed'}
 $ports=@((Get-NetTCPConnection -State Listen -OwningProcess $owner).LocalPort)
 foreach($port in @((Get-Content -Raw data\config.json | ConvertFrom-Json).inbounds.listen_port)+@(19091)){
  if($port -notin $ports){throw 'Listener missing'}
 }
} catch {
 Copy-Item data\previous.json data\config.json -Force
 Restart-Service $service
 exit 4
}
