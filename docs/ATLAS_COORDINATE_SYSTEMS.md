# ATLAS - Coordinate Systems

Getting this wrong produces a viewer that lies confidently. This document is the
single reference for every frame in the system.

## 1. COLMAP world frame

COLMAP writes, for each registered image, a rotation `qvec` and translation
`tvec` that map **world to camera**:

```text
X_cam = R_w2c @ X_world + tvec          R_w2c = qvec2rotmat(qvec)
C     = -R_w2c.T @ tvec                 camera centre in world coordinates
R_c2w = R_w2c.T
```

Camera space is +X right, +Y **down**, +Z **forward** (into the scene). The world
frame itself is arbitrary: it is whatever gauge the bundle adjuster settled on.
It has no defined axis alignment, no units and no origin other than camera one's
initial frame.

## 2. Projection

```text
X_cam = (u - cx) * Z / fx
Y_cam = (v - cy) * Z / fy
P_world = R_c2w @ [(u - cx)Z/fx, (v - cy)Z/fy, Z] + C
```

Supported camera models and their parameter order:

| Model | Parameters | fx / fy / cx / cy |
|---|---|---|
| SIMPLE_PINHOLE | f, cx, cy | f, f, cx, cy |
| PINHOLE | fx, fy, cx, cy | as given |
| SIMPLE_RADIAL | f, cx, cy, k | f, f, cx, cy |
| RADIAL | f, cx, cy, k1, k2 | f, f, cx, cy |
| OPENCV | fx, fy, cx, cy, k1, k2, p1, p2 | as given |
| OPENCV_FISHEYE | fx, fy, cx, cy, k1..k4 | as given |

Distortion is **not** applied when projecting through the undistorted model used by
the pipeline; ATLAS projects into the undistorted image, which is what
`image_undistorter` produces for dense work.

## 3. Two views, two renderings

The 3D viewer works in world coordinates transformed to a Y-up renderer:

```text
three.x = world.x
three.y = world.z
three.z = -world.y
```

The 2D map drops the world Z axis and draws the XY plane with screen-Y inverted.
Both views read the same manifest, so a selection is the same object in both.

## 4. "Up"

Up is estimated, not known. `up_axis_estimate` averages `-R_c2w[:, 1]` over all
cameras, exploiting the fact that camera +Y points down. The manifest states the
method verbatim: *"mean of camera up-vectors (-R_c2w[:,1]); estimated, not
gravity-aligned"*. Tilting cameras, held at different angles, make this estimate
weaker, and it is never claimed to be gravity.

## 5. Scale

Monocular photographs carry no metric information. ATLAS therefore:

- reports `scale_status: "relative"` and `units: "reconstruction_units"` in every manifest
- labels the 2D map scale bar "units (relative scale)"
- never converts to metres, feet or any physical unit

The synthetic validation capture confirms the reconstruction is self-consistent
(see ATLAS_VALIDATION_PLAN.md): the recovered camera heights are in ratio
1.041 : 1.087 against a ground truth of 1.043 : 1.086. That demonstrates metric
consistency up to an unknown global factor. It does not supply the factor.

## 6. Geo-referencing

There is none. `georeferenced: false` appears in every manifest. Turning a
relative reconstruction into a georeferenced one requires control points or sensor
data, neither of which this system accepts today.
