# Reelix smoke test: plan a finance Short and render a 5-second preview.
# Usage:  .\scripts\smoke.ps1
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\env.ps1"
$root = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $root 'target\release\reelix.exe'
$python = Join-Path $root '.venv\Scripts\python.exe'
$project = Join-Path $root 'out\smoke'

if (-not (Test-Path $exe)) { throw "build first: cargo build --release" }
if (-not (Test-Path $python)) { throw "create the venv first: uv venv --system-site-packages .venv" }

Write-Host "`n[1/3] doctor" -ForegroundColor Cyan
& $exe --root $root doctor

Write-Host "`n[2/3] plan" -ForegroundColor Cyan
if (Test-Path $project) { Remove-Item -Recurse -Force $project }
$env:PYTHONPATH = Join-Path $root 'brain'
& $python -m reelix_brain.cli plan --project $project --kind finance --topic "AAPL SMA crossover" --style finance
if ($LASTEXITCODE -ne 0) { throw "plan failed" }

Write-Host "`n[3/3] preview render" -ForegroundColor Cyan
& $exe --root $root render $project --preview
if ($LASTEXITCODE -ne 0) { throw "render failed" }

$probe = ffprobe -v error -show_entries stream=codec_name,width,height -of default=noprint_wrappers=1 (Join-Path $project 'preview.mp4')
$probe
if (-not ($probe -match 'h264') -or -not ($probe -match 'width=1080')) { throw "unexpected output" }
Write-Host "`nSMOKE OK" -ForegroundColor Green
