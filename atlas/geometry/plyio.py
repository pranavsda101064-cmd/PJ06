"""Minimal, dependency-free PLY reader/writer.

COLMAP writes PLY with extra per-vertex properties (normals) and sometimes faces,
so the reader walks the header instead of assuming a fixed layout.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

_TYPES = {
    "char": "i1", "uchar": "u1", "int8": "i1", "uint8": "u1",
    "short": "i2", "ushort": "u2", "int16": "i2", "uint16": "u2",
    "int": "i4", "uint": "u4", "int32": "i4", "uint32": "u4",
    "float": "f4", "float32": "f4", "double": "f8", "float64": "f8",
}


@dataclass
class PlyCloud:
    points: np.ndarray
    colors: np.ndarray | None = None
    normals: np.ndarray | None = None
    labels: np.ndarray | None = None
    label_names: list[str] | None = None

    @property
    def count(self) -> int:
        return int(self.points.shape[0])


def write_ply(path: Path, points: np.ndarray, colors: np.ndarray | None = None,
              normals: np.ndarray | None = None, labels: np.ndarray | None = None,
              label_names: list[str] | None = None) -> Path:
    """Write a binary little-endian PLY point cloud."""
    points = np.asarray(points, dtype=np.float32)
    if points.ndim != 2 or points.shape[1] != 3:
        raise ValueError("points must be an (N,3) array")
    has_color = colors is not None and len(colors) == len(points)
    has_normals = normals is not None and len(normals) == len(points)
    has_labels = labels is not None and len(labels) == len(points)

    header = ["ply", "format binary_little_endian 1.0"]
    if has_labels and label_names:
        # Class ids only mean something next to their names, so the mapping
        # travels with the file rather than living only in the manifest.
        for index, name in enumerate(label_names):
            header.append(f"comment atlas_label_{index}={name.replace(chr(32), chr(95))}")
    header.append(f"element vertex {len(points)}")
    header += ["property float x", "property float y", "property float z"]
    if has_normals:
        header += ["property float nx", "property float ny", "property float nz"]
    if has_color:
        header += ["property uchar red", "property uchar green", "property uchar blue"]
    if has_labels:
        header += ["property short atlas_label"]
    header.append("end_header")

    fields: list[tuple[str, str]] = [("x", "f4"), ("y", "f4"), ("z", "f4")]
    arrays: list[np.ndarray] = [points[:, 0], points[:, 1], points[:, 2]]
    if has_normals:
        nrm = np.asarray(normals, dtype=np.float32)
        fields += [("nx", "f4"), ("ny", "f4"), ("nz", "f4")]
        arrays += [nrm[:, 0], nrm[:, 1], nrm[:, 2]]
    if has_color:
        col = np.asarray(colors, dtype=np.uint8)
        fields += [("red", "u1"), ("green", "u1"), ("blue", "u1")]
        arrays += [col[:, 0], col[:, 1], col[:, 2]]
    if has_labels:
        fields.append(("atlas_label", "i2"))
        arrays.append(np.asarray(labels, dtype=np.int16))

    structured = np.empty(len(points), dtype=np.dtype(fields))
    for name, arr in zip([f[0] for f in fields], arrays):
        structured[name] = arr

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(("\n".join(header) + "\n").encode("ascii"))
        fh.write(structured.tobytes())
    return path


def read_ply(path: Path) -> PlyCloud:
    with open(path, "rb") as fh:
        raw_header = bytearray()
        while True:
            line = fh.readline()
            if not line:
                raise ValueError(f"truncated PLY header: {path}")
            raw_header.extend(line)
            if line.strip() == b"end_header":
                break
        header = raw_header.decode("ascii", errors="replace").splitlines()
        body_start = fh.tell()

        fmt = "binary_little_endian"
        vertex_count = 0
        vertex_props: list[tuple[str, str]] = []
        in_vertex = False
        label_names: dict[int, str] = {}
        for line in header:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "comment" and len(parts) >= 2 and parts[1].startswith("atlas_label_"):
                key, _, name = parts[1][len("atlas_label_"):].partition("=")
                if key.isdigit() and name:
                    label_names[int(key)] = name
                continue
            if parts[0] == "format":
                fmt = parts[1]
            elif parts[0] == "element":
                in_vertex = parts[1] == "vertex"
                if in_vertex:
                    vertex_count = int(parts[2])
            elif parts[0] == "property" and in_vertex and parts[1] != "list":
                vertex_props.append((parts[2], _TYPES[parts[1]]))

    if vertex_count == 0:
        raise ValueError(f"PLY has no vertices: {path}")

    names = [p[0] for p in vertex_props]
    if fmt == "ascii":
        data = np.loadtxt(path, skiprows=len(header), max_rows=vertex_count, ndmin=2)
        columns = {name: data[:, idx] for idx, name in enumerate(names)}
    else:
        dtype = np.dtype([(name, typ) for name, typ in vertex_props])
        with open(path, "rb") as fh:
            fh.seek(body_start)
            structured = np.frombuffer(fh.read(dtype.itemsize * vertex_count), dtype=dtype, count=vertex_count)
        columns = {name: structured[name] for name in names}

    points = np.stack([columns["x"], columns["y"], columns["z"]], axis=1).astype(np.float32)
    colors = None
    if all(k in columns for k in ("red", "green", "blue")):
        colors = np.stack([columns["red"], columns["green"], columns["blue"]], axis=1).astype(np.uint8)
    normals = None
    if all(k in columns for k in ("nx", "ny", "nz")):
        normals = np.stack([columns["nx"], columns["ny"], columns["nz"]], axis=1).astype(np.float32)
    labels = None
    if "atlas_label" in columns:
        labels = columns["atlas_label"].astype(np.int16)
    names_by_id = [label_names[k] for k in sorted(label_names)] or None
    return PlyCloud(points=points, colors=colors, normals=normals, labels=labels,
                    label_names=names_by_id)


def count_ply_vertices(path: Path) -> int:
    with open(path, "rb") as fh:
        for _ in range(200):
            line = fh.readline()
            if not line:
                break
            parts = line.decode("ascii", errors="replace").split()
            if len(parts) >= 3 and parts[0] == "element" and parts[1] == "vertex":
                return int(parts[2])
            if b"end_header" in line:
                break
    return 0
