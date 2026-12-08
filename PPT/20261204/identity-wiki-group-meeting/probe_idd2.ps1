$ErrorActionPreference = 'Stop'
try {
  [Windows.Devices.Display.Core.DisplayManager,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  [Windows.Devices.Display.Core.DisplayManagerOptions,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  $opts = [Windows.Devices.Display.Core.DisplayManagerOptions]::new()
  $m = [Windows.Devices.Display.Core.DisplayManager]::Create($opts)
  $adapters = $m.GetCurrentAdapters()
  Write-Output ('adapters: ' + $adapters.Count)
  foreach ($a in $adapters) { Write-Output ('adapter: ' + $a.Description + ' | ' + $a.AdapterId) }
  # Try creating an indirect display device (virtual monitor) without connecting yet
  $dev = $m.CreateDisplayDeviceForIndirectAdapter($adapters[0])
  Write-Output ('indirect device created: ' + $dev.Id)
  $m.Dispose()
} catch {
  Write-Output ('ERR: ' + $_.Exception.Message)
}
