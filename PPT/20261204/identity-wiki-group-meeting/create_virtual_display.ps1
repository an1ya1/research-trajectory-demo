$ErrorActionPreference = 'Stop'
[Windows.Devices.Display.Core.DisplayManager,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Display.Core.DisplayManagerOptions,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Display.Core.DisplayPath,Windows.Devices.Display.Core,ContentType=WindowsRuntime] | Out-Null

$opts = [Windows.Devices.Display.Core.DisplayManagerOptions]::new()
$mgr = [Windows.Devices.Display.Core.DisplayManager]::Create($opts)
$adapters = @($mgr.GetCurrentAdapters())
$dev = $mgr.CreateDisplayDeviceForIndirectAdapter($adapters[0], $adapters[0])
Start-Sleep -Milliseconds 500

# find the newly connected indirect target (not the physical one)
$targets = @($mgr.GetCurrentTargets())
$physical = $targets | Where-Object { $_.IsConnected -and $_.DeviceInterfacePath -match 'SDC418A' }
$candidates = $targets | Where-Object { $_.IsConnected -and $_.DeviceInterfacePath -notmatch 'SDC418A' }
Write-Output ('connected non-physical targets: ' + @($candidates).Count)
$newTarget = @($candidates)[0]
if (-not $newTarget) {
  # device created but target not auto-connected; try acquiring all and creating substate
  Write-Output 'no auto-connected indirect target; listing all connected:'
  $targets | Where-Object { $_.IsConnected } | ForEach-Object { Write-Output ('  ' + $_.DeviceInterfacePath) }
  $mgr.Dispose()
  exit 2
}
Write-Output ('new target: ' + $newTarget.DeviceInterfacePath)

$acq = $mgr.TryAcquireTargetsAndCreateEmptyState(@($newTarget))
Write-Output ('acquire result: ' + $acq.Result)
if ($acq.Result -ne 'Successful') { $mgr.Dispose(); exit 3 }
$state = $acq.State
$path = $state.CreateDisplayPath($newTarget)
$sourceModes = @($newTarget.GetAvailableSourceModes())
Write-Output ('source modes: ' + $sourceModes.Count)
$pick = $null
foreach ($sm in $sourceModes) {
  foreach ($tm in $sm.TargetModes) {
    if ($tm.SourceWidth -eq 1920 -and $tm.SourceHeight -eq 1080) { $pick = $tm; break }
  }
  if ($pick) { break }
}
if (-not $pick) {
  foreach ($sm in $sourceModes) { foreach ($tm in $sm.TargetModes) { $pick = $tm; break }; if ($pick) { break } }
}
if (-not $pick) { Write-Output 'no mode available'; $mgr.Dispose(); exit 4 }
Write-Output ('mode: ' + $pick.SourceWidth + 'x' + $pick.SourceHeight)
$path.SourceModeInfo = $pick
$path.TargetModeInfo = $pick
$null = $state.AddPath($path)
$apply = $mgr.TryApplyState($state)
Write-Output ('apply result: ' + $apply.Result)
if ($apply.Result -ne 'Successful') { $mgr.Dispose(); exit 5 }
Write-Output 'VIRTUAL DISPLAY ACTIVE'
while ($true) { Start-Sleep -Seconds 60 }
