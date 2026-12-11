# Start ATLAS on Windows with all locally installed models and CUDA enabled.
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$RepoDir = Split-Path -Parent $PSScriptRoot
Set-Location $RepoDir

if (-not $env:ATLAS_DATA_ROOT)  { $env:ATLAS_DATA_ROOT  = Join-Path $RepoDir "data_rail" }
if (-not $env:ATLAS_MODELS_DIR) { $env:ATLAS_MODELS_DIR = Join-Path $RepoDir "data\models" }
if (-not $env:ATLAS_COLMAP) {
    $colmapExe = Join-Path $RepoDir "tools\colmap\bin\colmap.exe"
    if (Test-Path $colmapExe) { $env:ATLAS_COLMAP = $colmapExe }
}
if (-not $env:ATLAS_ALLOW_GPU)   { $env:ATLAS_ALLOW_GPU   = "1" }
if (-not $env:ATLAS_MAPANYTHING) { $env:ATLAS_MAPANYTHING = "1" }
if (-not $env:ATLAS_PTV3)        { $env:ATLAS_PTV3        = "1" }
if (-not $env:ATLAS_MONO_DEPTH)  { $env:ATLAS_MONO_DEPTH  = "1" }
if (-not $env:ATLAS_3DGS)        { $env:ATLAS_3DGS        = "1" }
if (-not $env:ATLAS_RECON_PRESET){ $env:ATLAS_RECON_PRESET = "max" }

Write-Host "ATLAS  data   : $env:ATLAS_DATA_ROOT"
Write-Host "       models : $env:ATLAS_MODELS_DIR"
Write-Host "       colmap : $env:ATLAS_COLMAP"
Write-Host "       preset : $env:ATLAS_RECON_PRESET"
Write-Host "       url    : http://${BindHost}:${Port}/"

python -m atlas serve --host $BindHost --port $Port
