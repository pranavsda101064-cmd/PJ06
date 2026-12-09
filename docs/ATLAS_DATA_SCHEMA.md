# ATLAS - Data Schema

## 1. Filesystem layout

    <data_root>/
      atlas.db                              SQLite database (WAL)
      projects/<project_id>/
        images/<sha-prefixed>.jpg           originals, never rewritten
        thumbs/<image_id>.jpg               previews for the UI
        videos/<upload>.mp4                 the uploaded clip
        video_frames/<clip>/frame_0001.jpg  decoded frames
        runs/<run_id>/
          colmap/images/                    staged (hard links) for COLMAP
          colmap/sparse/0/                  cameras.bin, images.bin, points3D.bin
          colmap/dense/                     fused.ply, meshed.ply (when dense runs)
          colmap/colmap.log                 full stdout/stderr per command
          scene/points.ply                  cleaned point cloud (PLY)
          scene/points.bin                  packed browser cloud
          scene/mesh.ply                    optional mesh
          scene/manifest.json               what this scene contains
      logs/

## 2. Browser point format

`scene/points.bin` is a headerless array, little-endian, 15 bytes per point:

| Offset | Type | Meaning |
|---|---|---|
| 0 | float32 | x |
| 4 | float32 | y |
| 8 | float32 | z |
| 12 | uint8 | r |
| 13 | uint8 | g |
| 14 | uint8 | b |

NumPy equivalent: `np.dtype([("xyz","<f4",3),("rgb","u1",3)])`. This layout is what
makes a 750k-point scene load in the browser without a parser dependency.

## 3. Tables

Core:

- `projects`: one per environment; `metadata_json` holds the quality summary and
  last video report; `scale_status` is always `relative` today.
- `image_assets`: one row per stored image, with `sha256`, dimensions,
  `source_kind` (`image` or `video_frame`) and `stored_path` relative to the data root.
- `image_metadata`: EXIF fields, defensively parsed.
- `image_quality_reports`: blur, exposure, texture scores, duplicate link, flags.

Reconstruction:

- `reconstruction_runs`: preset, config, status, stage, `is_valid`, timings.
- `reconstruction_metrics`: registered/total images, sparse points, filtered
  points, mean reprojection error, peak RSS, duration.
- `camera_models`, `camera_poses`: intrinsics and per-image pose
  (quaternion + translation, world-to-camera). Unregistered images get a pose row
  with `registered = 0`, so coverage is auditable.
- `scene_versions`: versioned manifests; the highest version is current.
- `point_cloud_assets`, `mesh_assets`: artifact records with checksums.
- `reconstruction_logs`: per-run stage log.

Semantics:

- `object_classes`, `spatial_objects`, `object_observations`, `semantic_masks`,
  `spatial_relationships`: the 3D object graph, each observation traceable to the
  image it came from, each relationship carrying the rule that produced it.

Operations:

- `processing_jobs`, `job_events`: job state and an append-only event stream
  the UI polls.
- `model_registry`: the table in ATLAS_MODEL_REGISTRY.md.

## 4. Integrity rules

- An original image is written once; no stage rewrites it.
- Every artifact row stores a SHA-256 so corruption is detectable.
- Deleting a project is a deliberate operation; nothing in the pipeline deletes
  operator data.
- A failed run keeps its artifacts for diagnosis and is never promoted to current.
