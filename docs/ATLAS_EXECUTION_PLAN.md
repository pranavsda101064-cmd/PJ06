# ATLAS - Execution Plan

Each phase ends in a **gate**. ATLAS does not cross a gate that changes your device
without your explicit approval.

## Phase 0 - Read-only audit (ready now)

Deliverable: a hardware/software inventory of the Jetson, produced by
`scripts/audit_jetson.sh`.

- No sudo, no package changes, no power-mode changes.
- Writes only `~/atlas_audit`.

**Gate 0**: you have the audit output and have seen the compatibility findings.

## Phase 1 - Python environment on the device

```bash
bash scripts/setup_jetson.sh
```

Creates `~/.atlas-venv`, installs the minimal runtime dependencies from
`requirements-edge.txt`, then prints `atlas doctor`. No system packages are
touched.

**Gate 1**: `atlas doctor` output reviewed. If COLMAP is missing, continue to Phase 2.

## Phase 2 - COLMAP and ffmpeg (system packages - needs your approval)

These are the only steps that change system state, and they are yours to run:

```bash
sudo apt-get update
apt-get install -s colmap | head -40        # dry run: see exactly what would change
sudo apt-get install -y colmap ffmpeg
colmap -h | head -5                          # confirm the binary runs
```

**Gate 2**: COLMAP runs and reports whether it was built with CUDA.
If it was not, dense MVS is off the table by default, and that is recorded - not
hidden.

## Phase 3 - First real capture

1. `bash scripts/run_atlas.sh --lan` on the Jetson.
2. Open `http://<jetson-ip>:8000/` from the laptop.
3. Create an environment, upload 15-40 overlapping photographs (or one video).
4. Read the capture verdict before reconstructing. If it says `at_risk`, the
   warnings name what to fix.
5. Run reconstruction with `preview` first, then `standard`.

**Gate 3**: a valid scene version exists and the explorer renders it.

## Phase 4 - Measurement, not guesswork

```bash
bash scripts/run_atlas.sh          # in one shell
python scripts/benchmark.py        # in another, or after stopping the server
dmesg | tail -20                   # check for OOM kills
```

The benchmark writes `docs/benchmark_<host>.json`. Those numbers, not datasheet
numbers, decide which preset becomes the device default.

**Gate 4**: preset defaults updated from measured values.

## Phase 5 - Perception (optional, separate approval)

Install torch + transformers + checkpoints only if the measured memory headroom
allows it. Until then detection reports the missing dependency and creates nothing.

## Phase 6 - Hardening

- systemd unit for the server (a unit file is provided; enabling it is your call)
- nightly SQLite backup of `atlas.db` plus manifests
- a second capture of the same environment, to exercise change analysis

## What "done" means for this milestone

A validated end-to-end run on the Jetson, with real photographs, measured timings
and memory, and every unverified claim in these documents either confirmed or
corrected.
