# ATLAS - Official Third-Party Stack

Six public repositories make up the ATLAS core stack. They are acquired, one at
a time, into `third_party/` by `scripts/setup_third_party.sh`. Nothing in this
document is executed automatically by ATLAS: no clone, no `pip install`, no
checkpoint download happens at import, at first use, or in a background thread.

## 1. The stack, in the recommended download order

| # | Repository | Role in ATLAS | Licence | Status |
|---|---|---|---|---|
| 1 | [COLMAP](https://github.com/colmap/colmap) | core reconstruction (SfM + MVS) | BSD-3-Clause | approved |
| 2 | [Open3D](https://github.com/isl-org/Open3D) | point clouds, registration, mesh, visualisation | MIT | optional |
| 3 | [MapAnything](https://github.com/facebookresearch/map-anything) | alternative feed-forward metric 3D reconstruction | Apache-2.0 (code); checkpoints differ | research-only |
| 4 | [Grounding DINO](https://github.com/IDEA-Research/GroundingDINO) | text-prompted, open-set object detection | Apache-2.0 (verify the checkpoint card) | experimental |
| 5 | [SAM 2](https://github.com/facebookresearch/sam2) | promptable image segmentation | Apache-2.0 (verify the checkpoint card) | experimental |
| 6 | [Pointcept](https://github.com/Pointcept/Pointcept) / [Point Transformer V3](https://github.com/Pointcept/PointTransformerV3) | point-cloud perception and semantic segmentation | MIT | deferred |

The order is part of the contract. Rebuild the pipeline incrementally, one
entry at a time, so a failure at step *n* is attributable to step *n*.

## 2. One instruction: inspect before you install

Do **not** install all six on the Jetson at once. Before any environment
change, inspect compatibility with the existing JetPack, CUDA, PyTorch and the
8 GB shared-memory constraint:

```bash
bash scripts/audit_jetson.sh 2>&1 | tee ~/atlas_audit/audit.txt   # read-only hardware + wheel audit
bash scripts/setup_third_party.sh check                           # preflight + what is cloned
python -m atlas doctor                                            # what ATLAS can actually run
```

Then acquire source only, in order:

```bash
bash scripts/setup_third_party.sh clone --only colmap      # step 1
bash scripts/setup_third_party.sh clone --only open3d      # step 2
# ... one repository at a time, measuring between each ...
```

Admission gate per entry: clone → read its README and LICENSE → check the
aarch64 wheel / build requirements → install **that one** dependency → re-run
the audit and `python -m atlas doctor` → measure → decide on the next.

`scripts/setup_third_party.sh` never runs `pip`, never downloads a checkpoint,
never changes system packages, and never touches an existing venv.

## 3. What each entry is allowed to do in ATLAS

1. **COLMAP** - the only source of camera poses and sparse geometry. Probed at
   runtime with `colmap help`; dense PatchMatch runs only when the build
   advertises CUDA.
2. **Open3D** - optional fast path for filtering and registration. Absent means
   the NumPy implementation runs instead; nothing breaks.
3. **MapAnything** - alternative reconstruction path, evaluated against COLMAP
   on the same captures, never as a silent replacement.
4. **Grounding DINO** - open-vocabulary boxes for the inspection layer. Absent
   means zero detections and an explicit reason, not a silent empty result.
5. **SAM 2** - box-prompted masks over those detections. Tiny/small variants
   only: at 800-1000 px inputs this is the configuration targeted for 8 GB.
6. **Pointcept / PTv3** - point-cloud semantics on the reconstructed cloud.
   Deferred until its own CUDA build (`pointops`, FlashAttention) and an
   on-device benchmark say otherwise.

## 4. Checkpoints are operator-supplied

ATLAS never resolves a URL for a model. Set these yourself, after reading the
checkpoint card:

```bash
export ATLAS_GROUNDINGDINO_MODEL=/path/to/grounding-dino-tiny   # or a model id
export ATLAS_SAM2_CHECKPOINT=/path/to/sam2.1_hiera_tiny.pt
export ATLAS_MAPANYTHING_CHECKPOINT=/path/to/map-anything-apache.pth   # optional
export ATLAS_POINTCEPT_CHECKPOINT=/path/to/ptv3.pth                    # optional
```

Licence reminders that matter for a commercial ATLAS product:

- MapAnything ships two checkpoints: `facebook/map-anything-apache`
  (Apache-2.0) and `facebook/map-anything` (CC-BY-NC-4.0). Commercial work uses
  the Apache checkpoint, only.
- Grounding DINO and SAM 2 are Apache-2.0 in code; verify each checkpoint card
  before shipping.
- Open code does **not** mean every checkpoint or training dataset has
  unrestricted commercial-use rights.

## 5. Reporting

The state of the stack is reported, never assumed:

```bash
python -m atlas doctor            # per-entry: ready / cloned, incomplete / not cloned
curl -s localhost:8000/api/models # registry rows with licence and status
```

`atlas/third_party.py` holds the manifest; keep it, this document and
`scripts/setup_third_party.sh` in sync when an entry changes.

## 6. Still excluded

MASt3R (CC-BY-NC-SA-4.0), VGGT and VGGT-Omega (FAIR non-commercial +
transportation field-of-use restriction) remain excluded. They are not part of
this stack and must not be added to it without a licence review. See
[ATLAS_MODEL_REGISTRY.md](ATLAS_MODEL_REGISTRY.md).
