#!/usr/bin/env bash
# ============================================================================
# PROJECT ATLAS - Jetson read-only audit
# ----------------------------------------------------------------------------
# CHANGES NOTHING. Installs nothing. No sudo. No writes outside ~/atlas_audit.
# Produces one text report to paste back to the ATLAS agent.
# ============================================================================
set -uo pipefail

sec()  { printf '\n===== %s =====\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }

sec '00 SESSION'
echo "user=$(whoami) host=$(hostname)"
echo "date=$(date -Is)"
echo "cwd=$PWD"
echo "shell=$SHELL"

sec '01 OS / L4T'
grep -E '^(PRETTY_NAME|VERSION_ID|ID=|ARCH)' /etc/os-release 2>/dev/null
echo "kernel=$(uname -r)  arch=$(uname -m)"
[ -f /etc/nv_tegra_release ] && head -1 /etc/nv_tegra_release || echo 'no /etc/nv_tegra_release'
if have jetson_release; then jetson_release 2>&1 | head -15; else echo 'jetson_release: not installed'; fi

sec '02 CPU'
nproc
grep -m1 'model name' /proc/cpuinfo 2>/dev/null || grep -m1 'Hardware' /proc/cpuinfo
for c in 0 6; do
  g=/sys/devices/system/cpu/cpu$c/cpufreq/scaling_governor
  [ -f $g ] && echo "cpu$c governor=$(cat $g) max=$(cat /sys/devices/system/cpu/cpu$c/cpufreq/cpuinfo_max_freq 2>/dev/null)"
done
echo "loadavg=$(cat /proc/loadavg)"

sec '03 MEMORY'
free -m
echo "MemTotal_kB=$(awk '/MemTotal/{print $2}' /proc/meminfo) MemAvailable_kB=$(awk '/MemAvailable/{print $2}' /proc/meminfo)"
echo "zram:"; ls /sys/block 2>/dev/null | grep -E '^zram' | head -4

sec '04 DISK'
df -h / /home 2>/dev/null | sort -u
df -h --total 2>/dev/null | tail -1
echo '--- block devices ---'
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT 2>/dev/null | head -20
echo '--- writable home ---'
[ -w "$HOME" ] && echo "HOME=$HOME is writable" || echo "HOME=$HOME NOT writable"

sec '05 POWER / THERMAL'
if have nvpmodel; then nvpmodel -q 2>&1 | head -5; else echo 'nvpmodel: missing'; fi
echo "--- tegrastats 1 sample ---"
if have tegrastats; then timeout 4 tegrastats --interval 500 2>&1 | head -2 || echo 'tegrastats needs root or failed'; else echo 'tegrastats: missing'; fi
for t in /sys/devices/virtual/thermal/thermal_zone*/type; do
  z=$(dirname $t); n=$(cat $t); v=$(cat $z/temp 2>/dev/null)
  case $n in cpu*|gpu*|tj*) echo "$n = $v";; esac
done 2>/dev/null | head -8

sec '06 GPU / CUDA'
ls /dev/nvidia* /dev/nvhost-gpu /dev/nvhost-ctrl-gpu 2>/dev/null || echo 'no /dev/nvidia*, checking nvhost'
echo "--- /usr/local/cuda* ---"
ls -d /usr/local/cuda* 2>/dev/null || echo 'none'
[ -f /usr/local/cuda/version.json ] && head -c 400 /usr/local/cuda/version.json
echo '--- nvcc ---'
if have nvcc; then nvcc --version | tail -2; elif [ -x /usr/local/cuda/bin/nvcc ]; then /usr/local/cuda/bin/nvcc --version | tail -2; else echo 'nvcc: NOT FOUND'; fi
echo '--- cuda runtime libs ---'
ldconfig -p 2>/dev/null | grep -E 'libcudart|libcuda\.so|libcublas\.so' | head -8
echo '--- cuda dev headers ---'
[ -f /usr/local/cuda/include/cuda_runtime.h ] && echo 'cuda_runtime.h present' || echo 'cuda_runtime.h MISSING'
echo '--- cuda-toolkit apt packages ---'
dpkg -l 2>/dev/null | grep -E '^ii +(cuda-toolkit|cuda-nvcc|cuda-cudart|libcudnn)' | awk '{print $2, $3}' | head -10 || echo none

sec '07 TENSORRT / DEEPSTREAM'
dpkg -l 2>/dev/null | grep -iE '^ii +.*(tensorrt|nvinfer|deepstream)' | awk '{print $2, $3}' | head -12
ls /usr/src/tensorrt/bin 2>/dev/null | head -5
if have deepstream-app; then deepstream-app --version 2>&1 | head -3; else echo 'deepstream-app: not on PATH'; fi
ls /opt/nvidia/deepstream 2>/dev/null

sec '08 PYTHON'
which -a python3 2>/dev/null
python3 -V
python3 -c 'import sys; print("executable=" + sys.executable); print("prefix=" + sys.prefix)'
if have pip3; then pip3 --version; else echo 'pip3: missing'; fi
if python3 -m venv --help >/dev/null 2>&1; then echo 'venv: OK'; else echo 'venv: UNAVAILABLE (python3-venv not installed)'; fi
echo '--- existing venvs/conda (maxdepth 4) ---'
find "$HOME" -maxdepth 4 -name pyvenv.cfg -printf '%h\n' 2>/dev/null | head -10
have conda && echo "conda=$(conda --version)" || echo 'conda: no'

sec '09 PYTHON PACKAGE PROBE'
python3 - <<'PYEOF'
import importlib, sys
pkgs = ['numpy','cv2','PIL','scipy','sklearn','trimesh','torch','torchvision','open3d','pycolmap','tensorrt','pycuda','cupy','onnxruntime','transformers','fastapi','uvicorn','pydantic','sqlite3','psutil','exifread','pillow_heif','av','sam2','groundingdino']
for p in pkgs:
    try:
        m = importlib.import_module(p)
        v = getattr(m, '__version__', '?')
        print(f'{p:18s} PRESENT {v}')
    except Exception as e:
        print(f'{p:18s} missing  ({type(e).__name__})')
try:
    import torch
    print('torch.cuda.is_available =', torch.cuda.is_available())
    print('torch.version.cuda =', torch.version.cuda)
    if torch.cuda.is_available(): print('gpu =', torch.cuda.get_device_name(0))
except Exception:
    print('torch CUDA check skipped')
PYEOF

sec '10 PYPI WHEEL AVAILABILITY (aarch64 / this interpreter)'
python3 - <<'PYEOF'
import json, sys, urllib.request, platform
tag_plat = platform.machine()
py = sys.version_info
tags = {f'cp{py.major}{py.minor}', f'cp{py.major}{py.minor}t'}
want = ['numpy','scipy','opencv-python-headless','Pillow','pillow-heif','open3d','pycolmap','torch','torchvision','onnxruntime','trimesh','fastapi','uvicorn','python-multipart','exifread','psutil','httpx','pydantic','sqlalchemy','ultralytics','transformers','sam2','segment-anything','depth-anything-v2']
for pkg in want:
    url = f'https://pypi.org/pypi/{pkg}/json'
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            d = json.load(r)
    except Exception as e:
        print(f'{pkg:26s} FETCH-FAIL {type(e).__name__}'); continue
    ver = d['info']['version']
    lic = (d['info'].get('license') or '')[:28].replace(chr(10), ' ')
    ok = []
    for f in d['urls']:
        n = f['filename']
        if f['packagetype'] == 'bdist_wheel' and (n.endswith('py3-none-any.whl')):
            ok.append('any'); break
        if 'aarch64' in n and any(t in n for t in tags):
            ok.append(n.split('-')[-1]); break
    res = ('WHEEL:' + ok[0]) if ok else 'NO-AARCH64-WHEEL'
    print(f'{pkg:26s} {ver:14s} {res}  lic={lic}')
PYEOF

sec '11 SYSTEM PACKAGES (apt candidate, no install)'
for p in colmap ffmpeg libopencv-dev python3-venv build-essential cmake ninja-build libeigen3-dev libboost-all-dev libflann-dev libfreeimage-dev libgl1 libglew-dev patchelf exiftool; do
  v=$(apt-cache policy $p 2>/dev/null | awk '/Installed:/{i=$2} /Candidate:/{c=$2} END{print (i==""?"-":i) " (cand " (c==""?"-":c) ")"}')
  echo "$p: installed=$v"
done

sec '12 TOOLING'
for t in ffmpeg ffprobe git curl wget cmake make g++ ninja sqlite3 node npm docker unzip jq htop; do
  if have $t; then echo "$t: $(command -v $t)"; else echo "$t: MISSING"; fi
done
ffmpeg -version 2>/dev/null | head -1
node --version 2>/dev/null; npm --version 2>/dev/null

sec '13 NETWORK REACHABILITY'
for u in https://pypi.org https://files.pythonhosted.org https://github.com https://pypi.jetson-ai-lab.io https://huggingface.co; do
  code=$(curl -s -o /dev/null -m 12 -w '%{http_code}' $u 2>/dev/null)
  echo "$u -> ${code:-fail}"
done

sec '14 CAMERAS / STORAGE / PORTS'
ls /dev/video* 2>/dev/null || echo 'no /dev/video* (expected: no live cameras)'
ls /dev/ttyUSB* /dev/ttyACM* 2>/dev/null || echo 'no USB serial devices'
ss -tlnp 2>/dev/null | grep -E ':(8000|8080|5173|3000) ' || echo 'ports 8000/8080/5173/3000 free'

sec '15 CONTAINER / JETPACK PKGS'
dpkg -l 2>/dev/null | grep -E '^ii +nvidia-jetpack|^ii +nvidia-l4t-core' | awk '{print $2, $3}' | head -5
dpkg -l 2>/dev/null | grep -c '^ii' | sed 's/^/installed_packages=/'

sec '16 END'
echo 'audit complete'
