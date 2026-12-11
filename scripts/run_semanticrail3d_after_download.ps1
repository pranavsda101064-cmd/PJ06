$ErrorActionPreference = "Continue"
$repo = "D:\Hackthon\PJ06"
Set-Location $repo
$log = "D:\datasets\rail\SemanticRail3D\pipeline.log"
function Log($m){ $ts=(Get-Date).ToString("s"); "$ts $m" | Tee-Object -FilePath $log -Append }
Log "=== SemanticRail3D post-download pipeline started ==="
$zip="D:\datasets\rail\SemanticRail3D\SemanticRail3D_v2.zip"
$expected=7152899305
while($true){
  $curl = Get-Process curl -ErrorAction SilentlyContinue
  $size = if(Test-Path $zip){(Get-Item $zip).Length}else{0}
  Log ("download size={0:N1}MB/6821MB curl_running={1}" -f ($size/1MB), [bool]$curl)
  if($size -ge $expected){ Log "download size reached expected"; break }
  if(-not $curl -and $size -gt 0 -and $size -lt $expected){ Log "curl exited early (size mismatch). Resume with: curl.exe -L -C - -o $zip 'https://zenodo.org/records/15641832/files/SemanticRail3D_v2.zip?download=1'"; break }
  Start-Sleep 60
}
$size = if(Test-Path $zip){(Get-Item $zip).Length}else{0}
if($size -lt $expected){ Log "STOPPED: download incomplete"; exit 1 }
Log "verifying md5..."
$verify = python scripts/rail_dataset_status.py --verify | Tee-Object -FilePath $log -Append
$verifyText = ($verify | Out-String)
if($verifyText -notmatch '"md5_ok"\s*:\s*true'){ Log "STOPPED: md5 mismatch/corrupt download. Delete zip and restart clean."; exit 2 }
Log "extracting..."
python scripts/prepare_semanticrail3d.py --zip $zip --out "D:\datasets\rail\SemanticRail3D\extracted" | Tee-Object -FilePath $log -Append
Log "inspecting..."
python scripts/prepare_semanticrail3d.py --inspect "D:\datasets\rail\SemanticRail3D\extracted" | Tee-Object -FilePath $log -Append
Log "building manifest..."
python scripts/build_rail_manifest.py --root "D:\datasets\rail\SemanticRail3D\extracted" --out "D:\datasets\rail\manifests\semanticrail3d_manifest.json" | Tee-Object -FilePath $log -Append
$manifest = Get-Content "D:\datasets\rail\manifests\semanticrail3d_manifest.json" -Raw | ConvertFrom-Json
Log ("manifest total={0} train={1} val={2}" -f $manifest.counts.total,$manifest.counts.train,$manifest.counts.val)
if($manifest.counts.total -gt 0){
  Log "starting PTv3 rail fine-tune (small 4GB-safe settings)..."
  $env:CUDA_VISIBLE_DEVICES="0"
  & ".\.venvs\ptv3\Scripts\python.exe" scripts/finetune_ptv3_rail.py --manifest "D:\datasets\rail\manifests\semanticrail3d_manifest.json" --out "data/models/ptv3-rail" --epochs 5 --batch-size 1 --max-points 16000 --lr 0.0001 2>&1 | Tee-Object -FilePath $log -Append
  Log "fine-tune exit=$LASTEXITCODE"
} else {
  Log "No train/val pairs found by manifest builder; manual schema mapping needed. See inspect output."
}
Log "=== pipeline finished ==="
