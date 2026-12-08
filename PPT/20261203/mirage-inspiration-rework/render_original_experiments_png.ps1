$ErrorActionPreference = 'Stop'
$src = 'D:\research-trajectory-demo\research-trajectory-demo\PPT\20261203\mirage-inspiration-rework\preview-original-experiments\input.pptx'
$outDir = 'D:\research-trajectory-demo\research-trajectory-demo\PPT\20261203\mirage-inspiration-rework\preview-original-experiments\pages'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$ppt = $null
$pres = $null
try {
    $ppt = New-Object -ComObject PowerPoint.Application
    $pres = $ppt.Presentations.Open($src, $true, $false, $false)
    foreach ($n in @(2,3,9,12,15,16,17,18,19)) {
        $name = 'page-{0:D2}.png' -f $n
        $pres.Slides.Item($n).Export((Join-Path $outDir $name), 'PNG', 1600, 900)
    }
    Write-Output $outDir
}
finally {
    if ($pres -ne $null) { $pres.Close() }
    if ($ppt -ne $null) { $ppt.Quit() }
}
