$ErrorActionPreference = 'Stop'
[Windows.Devices.Display.Core.DisplayManager,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Display.Core.DisplayManagerOptions,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
$opts = [Windows.Devices.Display.Core.DisplayManagerOptions]::new()
$mgr = [Windows.Devices.Display.Core.DisplayManager]::Create($opts)
$adapters = @($mgr.GetCurrentAdapters())
$dev = $mgr.CreateDisplayDeviceForIndirectAdapter($adapters[0], $adapters[0])
Start-Sleep -Milliseconds 1000
$targets = @($mgr.GetCurrentTargets())
Write-Output ('total targets: ' + $targets.Count)
$i = 0
foreach ($t in $targets) {
  $modes = @()
  try { $modes = @($t.GetAvailableSourceModes()) } catch {}
  Write-Output ('[' + $i + '] connected=' + $t.IsConnected + ' stale=' + $t.IsStale + ' usage=' + $t.UsageKind + ' modes=' + $modes.Count + ' path=' + $t.DeviceInterfacePath)
  $i++
}
$mgr.Dispose()
