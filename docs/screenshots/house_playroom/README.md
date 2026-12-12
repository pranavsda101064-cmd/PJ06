# ATLAS Spatial Explorer — House Playroom Screenshots

Captured from the live ATLAS Spatial Explorer (`House Playroom`, `high` preset) showing both the **3D Spatial View** and **Top-Down 2D Map** across all reconstruction modes and added layers.

## Verified Run Summary

* **Project:** `House Playroom` (`30dd3a7b-1f5b-4ee5-8e06-73420dc7cd2a`)
* **Input:** `50` indoor photographs (`03_house_playroom`, `1264×832`, `exhaustive` matcher)
* **Registration:** `45 / 50` cameras aligned (`0.471 px` mean reprojection error)
* **Geometry:** `3,925` sparse points -> `784,027` fused Dense MVS stereo points -> **`611,464`** filtered scene points + Poisson mesh (`dense_mvs: ok`)
* **3D Gaussian Splatting:** **`500,000`** primitives (`PSNR: 14.4972`)
* **MapAnything Prediction Layer:** **`320,132`** predicted points (`0.63%` camera-span fit residual)
* **Depth Anything V2 Hypothesis Layer:** **`98,054`** unseen-region fill points (`5` fitted views)
* **PTv3 Semantic Labels:** **`200,000`** points labelled (`SemanticRail3D`, 7-class)
* **Detected 3D Objects (`50`):** `shelf`, `toy`, `tv`, `table`, `couch`, `chair`, `lamp`, and fused multi-label clusters

## Reconstruction Modes & Added Layers

### 1. Point Cloud (`Reconstructed points` + Top-Down 2D Map)
![Point Cloud](./01_point_cloud.png)

### 2. Surface Mesh (`Mesh surface` + Top-Down 2D Map)
![Mesh Surface](./02_mesh.png)

### 3. Camera Geometry (`Camera positions` [45 frustums] + `Reconstructed points` + Top-Down 2D Map)
![Camera Geometry](./03_camera_geometry.png)

### 4. Semantic 3D (`PTv3 labels` + `50` `Semantic objects` + Top-Down 2D Map)
![Semantic 3D](./04_semantic_3d.png)

### 5. 3D Gaussian Splatting (`500,000` primitives, SH-DC RGB + Top-Down 2D Map)
![Gaussian Splatting](./05_gaussian_splatting.png)

### 6. MapAnything Prediction Layer (`320,132` predicted points standalone + Top-Down 2D Map)
![MapAnything Prediction](./06_mapanything_prediction.png)

### 7. Combined Layers (`Reconstructed points` + `Camera positions` + `Semantic objects` + `Mesh surface` + `Mono-depth hypothesis` + `MapAnything prediction`)
![Combined Layers](./07_combined_layers.png)
