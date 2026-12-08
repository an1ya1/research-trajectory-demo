$ErrorActionPreference = 'Stop'
try {
  [Windows.Devices.Display.Core.DisplayManager,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  [Windows.Devices.Display.Core.DisplayManagerOptions,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  $opts = [Windows.Devices.Display.Core.DisplayManagerOptions]::new()
  $mgr = [Windows.Devices.Display.Core.DisplayManager]::Create($opts)
  $before = @($mgr.GetCurrentTargets()).Count
  $adapters = @($mgr.GetCurrentAdapters())
  $dev = $mgr.CreateDisplayDeviceForIndirectAdapter($adapters[0], $adapters[0])
  Start-Sleep -Milliseconds 800
  $targets = @($mgr.GetCurrentTargets())
  Write-Output ('targets before=' + $before + ' after=' + $targets.Count)
  foreach ($t in $targets) {
    Write-Output ('target: connected=' + $t.IsConnected + ' virtualTopo=' + $t.IsVirtualTopologyEnabled + ' usage=' + $t.UsageKind + ' path=' + $t.DeviceInterfacePath)
  }
  $mgr.Dispose()
} catch {
  Write-Output ('ERR: ' + $_.Exception.Message)
}
