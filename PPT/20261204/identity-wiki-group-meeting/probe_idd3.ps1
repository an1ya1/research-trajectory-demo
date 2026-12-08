$ErrorActionPreference = 'Stop'
try {
  [Windows.Devices.Display.Core.DisplayManager,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  [Windows.Devices.Display.Core.DisplayManagerOptions,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  $opts = [Windows.Devices.Display.Core.DisplayManagerOptions]::new()
  $m = [Windows.Devices.Display.Core.DisplayManager]::Create($opts)
  $adapters = @($m.GetCurrentAdapters())
  Write-Output ('adapter count: ' + $adapters.Count)
  $dev = $m.CreateDisplayDeviceForIndirectAdapter($adapters[0], $adapters[0])
  Write-Output ('indirect device created: ' + $dev.Id + ' state=' + $dev.State)
  # Do NOT connect; just verify creation capability, then dispose
  $m.Dispose()
  Write-Output 'PROBE OK (device not connected)'
} catch {
  Write-Output ('ERR: ' + $_.Exception.Message)
}
