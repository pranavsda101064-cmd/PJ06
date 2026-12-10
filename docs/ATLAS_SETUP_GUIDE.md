# ATLAS - Setup Guide

## 1. On this laptop (development)

```powershell
cd D:\Hackthon\PJ06
python -m pip install -r requirements-edge.txt
python -m pip install pytest              # tests only
python -m pytest -q                       # 70 tests

cd frontend
npm install
npm run build                             # produces frontend/dist
cd ..

python -m atlas doctor
python -m atlas serve                     # http://127.0.0.1:8000/
```

Without COLMAP the UI still runs; reconstruction reports that the engine is
missing. On this machine pycolmap 4.2.1 serves as the reconstruction engine.

## 2. Copying the project to the Jetson

From the laptop, after committing:

```bash
# option A: git (if the Jetson can reach the repo)
git clone <repo-url> ~/PJ06

# option B: straight copy over SSH
scp -r ./atlas ./frontend/dist ./scripts ./docs ./requirements-edge.txt ./pyproject.toml \
    user@jetson:~/PJ06/
```

The prebuilt `frontend/dist` is what makes Node.js unnecessary on the device.

## 3. On the Jetson

### 3.1 Audit first (read-only)

```bash
cd ~/PJ06
bash scripts/audit_jetson.sh 2>&1 | tee ~/atlas_audit/audit.txt
tail -n 60 ~/atlas_audit/audit.txt
```

### 3.2 Python environment (no sudo)

```bash
bash scripts/setup_jetson.sh
bash scripts/setup_jetson.sh --doctor
```

### 3.3 COLMAP and ffmpeg (your approval required)

```bash
sudo apt-get update
apt-get install -s colmap | head -40     # dry run first
sudo apt-get install -y colmap ffmpeg
colmap -h | head -5
```

### 3.4 Run

```bash
bash scripts/run_atlas.sh --lan
# then open http://<jetson-ip>:8000/ from the laptop
```

Defaults chosen for 8 GB: one worker, 750k browser point budget, data in
`~/atlas-data`, GPU disabled unless you set `ATLAS_ALLOW_GPU=1`.

### 3.5 Official third-party stack (source only, one entry at a time)

Do **not** install all six repositories at once. Inspect compatibility first,
then acquire source in the recommended order and measure between entries:

```bash
bash scripts/setup_third_party.sh check              # preflight + status, read-only
bash scripts/setup_third_party.sh clone --only colmap
python -m atlas doctor                               # what is actually ready now
# ... read third_party/colmap/README.md + LICENSE, install only what step 1 needs ...
bash scripts/setup_third_party.sh clone --only open3d
```

Full order, licences and gates: [ATLAS_OFFICIAL_STACK.md](ATLAS_OFFICIAL_STACK.md).
No checkpoint is ever downloaded; supply them via the `ATLAS_*` variables below.

## 4. Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `ATLAS_DATA_ROOT` | `./data` | where projects, DB and artifacts live |
| `ATLAS_COLMAP` | `colmap` | path to the COLMAP binary |
| `ATLAS_ALLOW_GPU` | `0` | permits GPU feature extraction when supported |
| `ATLAS_WORKERS` | `1` | concurrent jobs; keep at 1 on 8 GB |
| `ATLAS_MAX_FRONTEND_POINTS` | `1500000` | cap on points sent to the browser |
| `ATLAS_MAX_UPLOAD_MB` | `2048` | per-file upload limit |
| `ATLAS_HOST` / `ATLAS_PORT` | `127.0.0.1` / `8000` | bind address |
| `ATLAS_THIRD_PARTY_DIR` | `./third_party` | where the six official repositories are cloned |
| `ATLAS_GROUNDINGDINO_MODEL` | unset | local model directory for detection |
| `ATLAS_SAM2_CHECKPOINT` | unset | local SAM 2 checkpoint |
| `ATLAS_MAPANYTHING_CHECKPOINT` | unset | local MapAnything checkpoint (prefer the Apache one) |
| `ATLAS_POINTCEPT_CHECKPOINT` | unset | local Pointcept/PTv3 checkpoint |

## 5. Troubleshooting

| Symptom | Cause | Action |
|---|---|---|
| *COLMAP not found* pill | binary not on PATH | install COLMAP, or set `ATLAS_COLMAP` |
| run fails at `sparse_sfm` | too little overlap or texture | more views, more overlap, better light; check the quality verdict |
| `dense_status: skipped` | CPU-only COLMAP build | expected; sparse geometry is used and the reason is recorded |
| video upload fails | ffmpeg/ffprobe missing | install ffmpeg |
| device becomes unresponsive during a run | memory pressure | use the `preview` preset, lower `ATLAS_MAX_FRONTEND_POINTS`, check `dmesg` |
| page shows no point cloud | scene invalid or points.bin missing | check the run status; invalid runs are never promoted |
