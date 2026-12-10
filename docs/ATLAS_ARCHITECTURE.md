# ATLAS - Architecture

## 1. Edge-first constraints

The target is a Jetson Orin Nano 8 GB at 15 W with ~7.3 GiB usable RAM. Every
design choice below follows from that.

| Constraint | Consequence in the code |
|---|---|
| 8 GB RAM, shared CPU+GPU | one job worker by default (`ATLAS_WORKERS=1`); images downscaled before feature extraction; point clouds voxel-filtered before they reach the browser |
| No guarantee of a CUDA-enabled COLMAP | dense MVS is attempted and, if unsupported, degraded to sparse with a recorded reason |
| Wheels may not exist for aarch64 | Open3D and pycolmap are optional; every geometry path has a NumPy fallback |
| No Node.js on the device | the frontend is prebuilt to `frontend/dist` and served by the same Python process |
| Unreliable power/thermals | long work is cancellable and checkpointed into SQLite, so a killed run leaves a usable record |
| No internet at run time | no model is fetched at import; the optional `lightglue` matcher pulls its public weights once on first explicit use, then runs offline |

## 2. Process model

One Python process serves everything:

    browser  <--HTTP-->  FastAPI (atlas.api.app)
                            |-- static frontend (frontend/dist)
                            |-- SQLite (data/atlas.db)      metadata, jobs, events
                            |-- filesystem (data/projects/..) originals, clouds, manifests
                            '-- ThreadPoolExecutor (1 worker) -> pipeline stages

Long operations never run inside a request. A request creates a row in
`processing_jobs`, submits a callable to the worker pool and returns the job id.
The UI polls `/api/jobs/{id}`, which returns status, stage, progress and the last
events. Cancellation sets a `threading.Event` that the pipeline checks between
stages and that is passed into the COLMAP subprocess wrapper and ffmpeg decoding.

## 3. Module map

    atlas/
      config.py            settings + env overrides, one data root
      capabilities.py      runtime probe: what is actually installed
      db.py                schema + helpers (stdlib sqlite3, no ORM)
      storage.py           path layout, hashing, safe names
      pipeline.py          the stages, in order
      cli.py               python -m atlas doctor | serve | projects
      vision/
        ingest.py          hashing, dedupe, EXIF, thumbnails (originals never rewritten)
        quality.py         blur, exposure, texture, dHash duplicates, coverage verdict
        video.py           ffprobe/ffmpeg decode, frame selection
      reconstruction/
        base.py            config + presets + engine selection
        colmap_cli.py      subprocess adapter (primary)
        pycolmap_backend.py in-process adapter (alternative)
        parsing.py         cameras.bin / images.bin / points3D.bin readers
      geometry/
        plyio.py           PLY read/write without external deps
        pointcloud.py      filtering, bounds, up-axis, browser packing
        scene.py           manifest assembly
      perception/
        detector.py        GroundingDINO adapter (optional, never auto-downloads)
        segmenter.py       SAM 2 adapter (optional, requires a local checkpoint)
        fusion.py          2D box -> 3D support test -> object identity -> relationships
      jobs/runner.py       job rows, events, cancellation
      api/app.py           HTTP surface

## 4. Why these choices

- **SQLite, not a server database.** Zero configuration, atomic, survives power
  loss, and a single file is trivially backed up on an edge device.
- **Files for bulk data.** Point clouds do not belong in a database. Files plus a
  recorded checksum give integrity without bloating queries.
- **Two reconstruction adapters.** The COLMAP CLI is the reference implementation
  and the only one that can do dense MVS. The pycolmap adapter is a fallback for
  devices where the CLI is unavailable, and it is honest about not doing dense.
- **Own PLY and COLMAP readers.** They keep the pipeline independent of optional
  packages and make the format assumptions explicit and testable.
- **Prebuilt frontend.** Serving static files removes Node.js, a build toolchain and
  ~300 MB of dependencies from the device.

## 5. Failure behaviour

| Failure | Behaviour |
|---|---|
| COLMAP missing | run fails at stage `setup` with the binary path that was searched |
| Too few matching features | run fails at `sparse_sfm` with a message about overlap/texture |
| Dense MVS unsupported | run continues; `geometry_source: sparse_sfm`, `dense_status: skipped`, reason recorded |
| ffmpeg missing, video uploaded | job fails with an explicit install hint; images still work |
| Perception models absent | detection job reports the missing dependency and creates no objects |
| User cancels | run marked cancelled at the stage boundary; partial artifacts remain for inspection |
