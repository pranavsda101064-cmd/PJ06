import * as THREE from "three";
import { Scene } from "./api";

export type WorldBasis = {
  right: THREE.Vector3;
  up: THREE.Vector3;
  forward: THREE.Vector3;
  matrix: THREE.Matrix4;
};

/**
 * Build a right-handed rotation mapping COLMAP world -> Three.js Y-up
 * (+X right, +Y up aligned to scene.coordinate_frame.up_axis_estimate,
 *  -Z forward in the cameras' viewing direction so +Z faces the viewer).
 */
export function buildWorldBasis(scene: Scene): WorldBasis {
  const rawUp = scene.coordinate_frame?.up_axis_estimate;
  const up = new THREE.Vector3(
    rawUp && rawUp.length === 3 ? rawUp[0] : 0,
    rawUp && rawUp.length === 3 ? rawUp[1] : -1,
    rawUp && rawUp.length === 3 ? rawUp[2] : 0
  );
  if (up.lengthSq() < 1e-8) {
    up.set(0, -1, 0);
  } else {
    up.normalize();
  }

  const fwd = new THREE.Vector3(0, 0, 0);
  for (const cam of scene.cameras || []) {
    const R = cam.rot_c2w;
    if (R && R.length === 3) {
      fwd.x += R[0][2];
      fwd.y += R[1][2];
      fwd.z += R[2][2];
    }
  }
  if (fwd.lengthSq() < 1e-8) {
    fwd.set(0, 0, 1);
  }
  // Project forward orthogonal to up
  fwd.addScaledVector(up, -fwd.dot(up));
  if (fwd.lengthSq() < 1e-8) {
    fwd.set(0, 0, 1).addScaledVector(up, -up.z);
    if (fwd.lengthSq() < 1e-8) {
      fwd.set(1, 0, 0).addScaledVector(up, -up.x);
    }
  }
  fwd.normalize();

  // right = fwd x up  (for up=(0,-1,0), fwd=(0,0,1) -> right=(1,0,0))
  const right = new THREE.Vector3().crossVectors(fwd, up).normalize();
  // Re-orthogonalize fwd = up x right
  const forward = new THREE.Vector3().crossVectors(up, right).normalize();

  const matrix = new THREE.Matrix4().set(
    right.x, right.y, right.z, 0,
    up.x, up.y, up.z, 0,
    -forward.x, -forward.y, -forward.z, 0,
    0, 0, 0, 1
  );
  return { right, up, forward, matrix };
}

export function worldToThree(v: number[], basis: WorldBasis): THREE.Vector3 {
  const x = v[0], y = v[1], z = v[2];
  return new THREE.Vector3(
    basis.right.x * x + basis.right.y * y + basis.right.z * z,
    basis.up.x * x + basis.up.y * y + basis.up.z * z,
    -(basis.forward.x * x + basis.forward.y * y + basis.forward.z * z)
  );
}

export function worldToTopDown(v: number[], basis: WorldBasis): [number, number] {
  const x = v[0], y = v[1], z = v[2];
  return [
    basis.right.x * x + basis.right.y * y + basis.right.z * z,
    basis.forward.x * x + basis.forward.y * y + basis.forward.z * z,
  ];
}
