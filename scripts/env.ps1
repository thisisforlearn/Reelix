# Dot-source this before building:  . .\scripts\env.ps1
# Keeps every cache/artifact on D: (C: has almost no free space).
$env:CARGO_HOME = "D:\no-slop\.cargo-home"
$env:CARGO_TARGET_DIR = "D:\no-slop\target"
$env:TMP = "D:\no-slop\.tmp"
$env:TEMP = "D:\no-slop\.tmp"
$env:UV_CACHE_DIR = "D:\no-slop\.uv-cache"
$env:HF_HOME = "D:\no-slop\models\hf"
$env:PIP_CACHE_DIR = "D:\no-slop\.uv-cache\pip"
# 16 GB shared with the iGPU: uncapped BLAS threads can exhaust memory.
$env:OPENBLAS_NUM_THREADS = "2"
$env:OMP_NUM_THREADS = "2"
$env:MKL_NUM_THREADS = "2"
$env:NUMEXPR_NUM_THREADS = "2"
Write-Host "Reelix env: CARGO_HOME=$env:CARGO_HOME TARGET=$env:CARGO_TARGET_DIR TMP=$env:TMP"
