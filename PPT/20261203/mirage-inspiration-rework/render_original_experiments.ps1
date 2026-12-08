$ErrorActionPreference = 'Stop'
$src = 'D:\research-trajectory-demo\research-trajectory-demo\PPT\20261203\mirage-inspiration-rework\preview-original-experiments\input.pptx'
$outDir = 'D:\research-trajectory-demo\research-trajectory-demo\PPT\20261203\mirage-inspiration-rework\preview-original-experiments'
$pdf = Join-Path $outDir 'original-experiments.pdf'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$ppt = $null
$pres = $null
try {
    $ppt = New-Object -ComObject PowerPoint.Application
    $pres = $ppt.Presentations.Open($src, $true, $false, $false)
    $pres.SaveAs($pdf, 32)
    Write-Output $pdf
}
finally {
    if ($pres -ne $null) { $pres.Close() }
    if ($ppt -ne $null) { $ppt.Quit() }
}
