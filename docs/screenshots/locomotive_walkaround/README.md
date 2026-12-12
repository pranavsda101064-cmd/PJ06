# ATLAS Spatial Explorer — Locomotive Walkaround Screenshots

Captured from the live ATLAS Spatial Explorer (`Locomotive Walkaround`, `high` preset) showing both the **3D Spatial View** and **Top-Down 2D Map** across all reconstruction modes and added layers.

## Verified Run Summary

* **Project:** `Locomotive Walkaround` (`3d30df60-ea47-422e-a19b-50192121cc74`)
* **Input:** `tandt_train_walkaround.mp4` (`60` video frames, `exhaustive` matcher)
* **Registration:** `60 / 60` cameras aligned (`0.417 px` mean reprojection error)
* **Geometry:** `10,506` sparse points -> `565,095` fused Dense MVS stereo points -> **`441,769`** filtered scene points + Poisson mesh (`dense_mvs: ok`)
* **3D Gaussian Splatting:** **`441,769`** primitives (`PSNR: 11.5286`)
* **MapAnything Prediction Layer:** **`342,068`** predicted points (`0.30%` camera-span fit residual)
* **PTv3 Semantic Labels:** **`200,000`** points labelled (`SemanticRail3D`, 7-class)
* **Detected 3D Objects (`12`):** `locomotive`, `cone`, `rail` (x4), `wheel` (x4), `bogie rail`, `bogie`

## Reconstruction Modes & Added Layers

### 1. Point Cloud (`Reconstructed points` + Top-Down 2D Map)
![Point Cloud](./01_point_cloud.png)

### 2. Surface Mesh (`Mesh surface` + Top-Down 2D Map)
![Mesh Surface](./02_mesh.png)

### 3. Camera Geometry (`Camera positions` [60 frustums] + `Reconstructed points` + Top-Down 2D Map)
![Camera Geometry](./03_camera_geometry.png)

### 4. Semantic 3D (`PTv3 labels [SemanticRail3D]` + `Semantic objects` + Top-Down 2D Map)
![Semantic 3D](./04_semantic_3d.png)

### 5. 3D Gaussian Splatting (`441,769` primitives, SH-DC RGB + Top-Down 2D Map)
![Gaussian Splatting](./05_gaussian_splatting.png)

### 6. MapAnything Prediction Layer (`342,068` predicted points standalone + Top-Down 2D Map)
![MapAnything Prediction](./06_mapanything_prediction.png)

### 7. Combined Layers (`Reconstructed points` + `Camera positions` + `Semantic objects` + `Mesh surface` + `MapAnything prediction`)
![Combined Layers](./07_combined_layers.png)
