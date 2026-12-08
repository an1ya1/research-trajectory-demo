$ErrorActionPreference = 'Continue'
$log = 'D:\research-trajectory-demo\research-trajectory-demo\PPT\20261204\identity-wiki-group-meeting\idd_cleanup_result.txt'
$k1 = 'HKLM:\SYSTEM\CurrentControlSet\Enum\ROOT\DISPLAY\0000\Device Parameters'
$k2 = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0001'
foreach ($n in @('oray.idd.monitor.max','oray.idd.modes.default','oray.idd.modes.support')) {
  Remove-ItemProperty -Path $k1 -Name $n -ErrorAction SilentlyContinue
  Remove-ItemProperty -Path $k2 -Name $n -ErrorAction SilentlyContinue
}
$n1 = (Get-Item $k1).GetValueNames() -join ','
$n2 = (Get-Item $k2).GetValueNames() -join ','
"devparam: $n1" | Out-File $log -Encoding utf8
"class: $n2" | Out-File $log -Append -Encoding utf8
pnputil /restart-device 'ROOT\DISPLAY\0000' | Out-Null
"restarted" | Out-File $log -Append -Encoding utf8
