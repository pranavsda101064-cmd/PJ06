import { useState } from "react";
import { api, Capabilities, Project } from "../lib/api";

export default function Dashboard({
  projects,
  onOpen,
  onChanged,
  caps,
}: {
  projects: Project[];
  onOpen: (id: string) => void;
  onChanged: () => void;
  caps: Capabilities | null;
}) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const create = async () => {
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const p = await api.createProject(name.trim(), "");
      setName("");
      onChanged();
      onOpen(p.id);
    } catch (e: any) {
      setError(String(e.message ?? e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <section className="hero">
        <h1>Photograph-driven spatial intelligence</h1>
        <p>
          Upload overlapping photographs of one environment. ATLAS reconstructs verified camera positions and a real
          point cloud with COLMAP, processes the geometry, and lets you inspect it in synchronised 2D and 3D views.
        </p>
        <div className="hero-note">
          Everything runs on this device. No cloud services, no external sensors, no fabricated geometry - if a stage
          cannot run, it says so.
        </div>
      </section>

      <section className="panel">
        <h2>New environment</h2>
        <div className="row">
          <input
            className="input"
            placeholder="e.g. Railway platform - north end, first capture"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && create()}
          />
          <button className="btn primary" onClick={create} disabled={busy || !name.trim()}>
            {busy ? "Creating..." : "Create"}
          </button>
        </div>
        {error && <div className="alert error">{error}</div>}
      </section>

      <section className="panel">
        <h2>Environments</h2>
        {projects.length === 0 && <div className="empty">No environments yet. Create one to begin a capture.</div>}
        <div className="grid">
          {projects.map((p) => (
            <button key={p.id} className="card" onClick={() => onOpen(p.id)}>
              <div className="card-title">{p.name}</div>
              <div className="card-meta">
                <span>{p.image_count ?? 0} images</span>
                <span className={"tag " + p.status}>{p.status}</span>
              </div>
              <div className="card-foot">
                scale: {p.scale_status} · updated {new Date(p.updated_at).toLocaleString()}
              </div>
              {p.metadata?.quality_summary && (
                <div className={"card-warn " + p.metadata.quality_summary.verdict}>
                  capture verdict: {p.metadata.quality_summary.verdict.replace("_", " ")}
                </div>
              )}
            </button>
          ))}
        </div>
      </section>

      {caps && (
        <section className="panel">
          <h2>Runtime &amp; Installed Models</h2>
          <div className="kv-grid">
            <div><span>COLMAP</span><b>{caps.colmap?.binary ?? "not found"}</b></div>
            <div><span>COLMAP Dense CUDA</span><b>{caps.colmap?.dense_cuda ? "available" : "unavailable"}</b></div>
            <div><span>MapAnything</span><b>{caps.mapanything?.available ? (caps.mapanything?.allowed ? "ready" : "installed (ATLAS_MAPANYTHING=0)") : "absent"}</b></div>
            <div><span>Depth Anything V2</span><b>{caps.mono_depth?.available ? (caps.mono_depth?.allowed ? "ready" : "installed (ATLAS_MONO_DEPTH=0)") : "absent"}</b></div>
            <div><span>PTv3 Semantics</span><b>{caps.ptv3?.available ? (caps.ptv3?.allowed ? "ready" : "installed (ATLAS_PTV3=0)") : "absent"}</b></div>
            <div><span>Grounding DINO / SAM 2</span><b>{caps.detector?.available ? (caps.segmenter?.available ? "both ready" : "detector only") : "absent"}</b></div>
            <div><span>ALIKED + LightGlue</span><b>{caps.lightglue?.available ? "ready" : "absent"}</b></div>
            <div><span>GPU</span><b>{caps.torch?.cuda_available ? caps.torch?.device : "CPU only"}</b></div>
            <div><span>Open3D</span><b>{caps.open3d?.version ?? "scipy k-NN path"}</b></div>
            <div><span>Data root</span><b className="mono">{caps.data_root}</b></div>
          </div>
        </section>
      )}
    </div>
  );
}
