$ErrorActionPreference = 'Continue'
$log = 'D:\research-trajectory-demo\research-trajectory-demo\PPT\20261204\identity-wiki-group-meeting\idd_setup_result.txt'
$k = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0001'
try {
  Set-ItemProperty -Path $k -Name 'oray.idd.monitor.max' -Value 1 -Type DWord -ErrorAction Stop
  Set-ItemProperty -Path $k -Name 'oray.idd.modes.default' -Value '1920,1080,60' -Type String -ErrorAction Stop
  $v = (Get-Item $k).GetValue('oray.idd.monitor.max')
  "values written, monitor.max=$v" | Out-File $log -Encoding utf8
} catch {
  "WRITE ERR: $($_.Exception.Message)" | Out-File $log -Encoding utf8
  exit 1
}
try {
  Restart-PnpDevice -InstanceId 'ROOT\DISPLAY\0000' -Confirm:$false -ErrorAction Stop
  Start-Sleep -Seconds 3
  $st = (Get-PnpDevice -InstanceId 'ROOT\DISPLAY\0000').Status
  "restart done, status=$st" | Out-File $log -Append -Encoding utf8
} catch {
  "RESTART ERR: $($_.Exception.Message)" | Out-File $log -Append -Encoding utf8
}
Add-Type -AssemblyName System.Windows.Forms
$screens = [System.Windows.Forms.Screen]::AllScreens | ForEach-Object { $_.DeviceName + ' ' + $_.Bounds }
("screens: " + ($screens -join ' | ')) | Out-File $log -Append -Encoding utf8
