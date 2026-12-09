# ATLAS - Product Specification

## 1. What ATLAS is

ATLAS turns a set of photographs or a video of one physical environment into an
inspectable 3D representation on the device that captured it. The operator gets:

- a verified camera pose for every image that COLMAP could register
- a real point cloud derived from those poses (never from a generative model)
- an honest record of what failed and why
- a 2D/3D explorer where the map and the spatial view are two projections of the
  same scene version

## 2. Inputs

Only two kinds of input exist. There is no live camera connection, no RTSP
stream, no drone telemetry and no GPS.

| Input | Path |
|---|---|
| Still photographs | upload or `POST /api/projects/{id}/images` |
| Video | upload or `POST /api/projects/{id}/videos`, decoded to bounded frames |

Supported stills: JPG, JPEG, PNG, WebP, HEIC, HEIF.
Supported video: MP4, MOV, AVI, MKV, M4V, WebM.

## 3. Non-goals

Stated explicitly so the system is never judged against a promise it does not make:

- **No absolute scale.** A single-camera capture has no metric reference. Every
  scene carries `scale_status: "relative"` and `units: "reconstruction_units"`.
  Nothing is ever labelled in metres.
- **No georeferencing.** `georeferenced: false` is present in every manifest.
- **No live sensing.** Cameras, LiDAR, GPS and IMU are out of scope.
- **No cloud inference.** No request leaves the device except the browser's own
  same-origin calls to the local server.
- **No generative completion.** Missing geometry stays missing.

## 4. Honesty rules (enforced in code, not just in prose)

1. A stage that cannot run reports the missing dependency. It does not silently
   substitute a weaker method and present it as equivalent.
2. Dense MVS that fails degrades to sparse geometry, and the reason is written to
   `dense_status` / `dense_reason` in the manifest and the run log.
3. Images that fail to register are listed in `unregistered_images`. They are
   never dropped silently.
4. A reconstruction that fails the validity gate (>= 3 registered cameras and
   >= 100 sparse points) is stored but marked invalid, and can never replace a
   previously valid scene version.
5. Object relationships (near, inside, above, below) are computed from geometry
   rules only, and each one records the rule that produced it.
6. Detections with no geometric support remain 2D observations and are not
   promoted into 3D objects.

## 5. Users

- **Field operator**: captures photographs or video, checks the capture verdict,
  runs a reconstruction, looks at the result.
- **Analyst**: opens the explorer, selects objects, inspects source photographs and
  relationships.
- **Maintainer**: runs the audit and benchmark scripts, decides what the device can
  actually do.

## 6. Success criteria

| Criterion | Measured by |
|---|---|
| Reconstruction runs end to end on the target device | a real capture, plus `scripts/benchmark.py` output |
| No fabricated geometry | every scene version traces to a COLMAP model on disk |
| Failure is legible | a failed run names the stage and the reason |
| Explorer is usable at edge point counts | point budget enforced before the browser sees data |
| Restart safe | SQLite + files; no in-memory state is required to reopen a scene |
