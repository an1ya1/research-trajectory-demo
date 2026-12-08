$ErrorActionPreference = 'Stop'
try {
  [Windows.Devices.Display.Core.DisplayManager,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  [Windows.Devices.Display.Core.DisplayManagerOptions,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  [Windows.Devices.Display.Core.DisplayTarget,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
  $opts = [Windows.Devices.Display.Core.DisplayManagerOptions]::new()
  $m = [Windows.Devices.Display.Core.DisplayManager]::Create($opts)
  $t = $m.CreateIndirectDisplayTarget()
  Write-Output ('CreateIndirectDisplayTarget OK: ' + $t.FriendlyName)
  $m.Dispose()
} catch {
  Write-Output ('ERR: ' + $_.Exception.Message)
}
