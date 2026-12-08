$ErrorActionPreference = 'Continue'
$log = 'D:\research-trajectory-demo\research-trajectory-demo\PPT\20261204\identity-wiki-group-meeting\idd_devparam_result.txt'
$k = 'HKLM:\SYSTEM\CurrentControlSet\Enum\ROOT\DISPLAY\0000\Device Parameters'
try {
  Set-ItemProperty -Path $k -Name 'oray.idd.monitor.max' -Value 1 -Type DWord -ErrorAction Stop
  Set-ItemProperty -Path $k -Name 'oray.idd.modes.default' -Value '1920,1080,60' -Type String -ErrorAction Stop
  $names = (Get-Item $k).GetValueNames() -join ','
  "devparam written: $names" | Out-File $log -Encoding utf8
} catch {
  "WRITE ERR: $($_.Exception.Message)" | Out-File $log -Encoding utf8
  exit 1
}
$r = pnputil /restart-device 'ROOT\DISPLAY\0000' 2>&1
("restart: " + ($r -join ' ')) | Out-File $log -Append -Encoding utf8
Start-Sleep -Seconds 3
Add-Type -AssemblyName System.Windows.Forms
$screens = [System.Windows.Forms.Screen]::AllScreens | ForEach-Object { $_.DeviceName + ' ' + $_.Bounds }
("screens: " + ($screens -join ' | ')) | Out-File $log -Append -Encoding utf8
