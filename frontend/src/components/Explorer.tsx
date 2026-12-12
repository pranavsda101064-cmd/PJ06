import { useEffect, useMemo, useState } from "react";
import { api, classColor, Scene } from "../lib/api";
import Viewer3D from "./Viewer3D";
import Map2D from "./Map2D";
import GaussianSplatViewer from "../viewers/GaussianSplatViewer/GaussianSplatViewer";

const LAYER_DEFS = [
  { key: "points", label: "Reconstructed points" },
  { key: "cameras", label: "Camera positions" },
  { key: "objects", label: "Semantic objects" },
  { key: "mesh", label: "Mesh surface" },
  { key: "mono", label: "Mono-depth hypothesis (unverified)" },
  { key: "mapanything", label: "MapAnything prediction (unverified)" },
  { key: "ptv3", label: "PTv3 labels (research-only)" },
] as const;

export default function Explorer({ projectId, onBack }: { projectId: string; onBack: () => void }) {
  const [scene, setScene] = useState<Scene | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<"pointcloud" | "mesh" | "camera" | "semantic" | "gaussian">("pointcloud");
  const [layers, setLayers] = useState({
    points: true,
    cameras: true,
    objects: true,
    mesh: true,
    mono: false,
    mapanything: false,
    ptv3: false,
  });
  const [search, setSearch] = useState("");
  const [pointScale, setPointScale] = useState(1.0);
  const [darkBg, setDarkBg] = useState(true);
  const [resetSignal, setResetSignal] = useState(0);

  useEffect(() => {
    api
      .scene(projectId)
      .then((s) => {
        setScene(s);
        if (s.mapanything?.status === "ok" && s.points.count < 500) {
          setLayers((prev) => ({ ...prev, mapanything: true }));
        }
      })
      .catch((e) => setError(String(e.message ?? e)));
  }, [projectId]);

  const selected = useMemo(() => scene?.objects.find((o) => o.id === selectedId) ?? null, [scene, selectedId]);

  const pointsUrl = api.pointsUrl(projectId);
  const monoDepthUrl = api.monoDepthUrl(projectId);
  const mapanythingUrl = api.mapanythingUrl(projectId);
  const ptv3LabelsUrl = api.ptv3LabelsUrl(projectId);

  const filteredObjects = useMemo(() => {
    if (!scene) return [];
    const q = search.trim().toLowerCase();
    if (!q) return scene.objects;
    return scene.objects.filter((o) => o.class_name.toLowerCase().includes(q));
  }, [scene, search]);

  if (error) {
    return (
      <div className="page">
        <button className="btn ghost" onClick={onBack}>&larr; Back</button>
        <div className="alert error">{error}</div>
        <div className="panel">Run a reconstruction first: the explorer only shows verified geometry.</div>
      </div>
    );
  }
  if (!scene) return <div className="page"><div className="empty">Loading scene...</div></div>;

  const frame = scene.coordinate_frame;

  return (
    <div className="explorer">
      <aside className="side">
        <button className="btn ghost" onClick={onBack}>&larr; Capture</button>
        <h3>Layers</h3>
        {LAYER_DEFS.map((l) => (
          <label key={l.key} className="check">
            <input
              type="checkbox"
              checked={(layers as any)[l.key]}
              onChange={(e) => setLayers({ ...layers, [l.key]: e.target.checked })}
            />
            {l.label}
          </label>
        ))}

        <h3>Coordinates</h3>
        <div className="stat">
          <span>Scale status</span>
          <b className={"scale " + frame.scale_status}>{frame.scale_status}</b>
        </div>
        <div className="stat"><span>Units</span><b>{frame.units}</b></div>
        <div className="stat"><span>Georeferenced</span><b>{String(frame.georeferenced)}</b></div>
        <div className="hint small">{frame.up_axis_method}</div>

        <h3>Reconstruction</h3>
        <div className="stat"><span>Registered</span><b>{scene.metrics.images_registered} cams</b></div>
        <div className="stat"><span>Scene points</span><b>{scene.points.count.toLocaleString()}</b></div>
        <div className="stat"><span>Sparse points</span><b>{scene.metrics.sparse_points.toLocaleString()}</b></div>
        <div className="stat">
          <span>Reproj. error</span>
          <b>{scene.metrics.mean_reprojection_error != null ? scene.metrics.mean_reprojection_error.toFixed(3) + " px" : "-"}</b>
        </div>
        <div className="stat"><span>Geometry</span><b>{scene.geometry_label ?? scene.geometry_source}</b></div>
        <div className="stat"><span>Matcher</span><b>{scene.matcher ?? "-"}</b></div>
        {scene.dense_status && (
          <div className="stat"><span>Dense MVS</span><b>{scene.dense_status}</b></div>
        )}
        <div className="stat"><span>Scene v</span><b>{scene.version}</b></div>
        {(scene.pointcloud?.method === "densified_sparse" || scene.pointcloud?.method === "sparse_sfm") && (
          <div className="alert warn" style={{marginTop:8}}>
            Sparse/interpolated geometry ({scene.pointcloud?.method}). This causes scattered pixels. Re-run with <b>Max</b> preset on GPU + enough overlapping sharp frames for dense MVS/3DGS.
          </div>
        )}
        {scene.gaussian_splatting?.status === "ok" && (
          <div className="hint small">3DGS ready ({(scene.gaussian_splatting as any).gaussian_count?.toLocaleString?.() ?? (scene.gaussian_splatting as any).gaussian_count ?? (scene.gaussian_splatting.metrics as any)?.gaussians} gaussians). Switch mode to <b>Gaussian Splat</b> for photoreal appearance.</div>
        )}
        {scene.dense_report && (
          <div className="hint small">
            Dense gate: {scene.dense_report.fused_points?.toLocaleString() ?? "?"} fused stereo points
            (minimum {scene.dense_report.min_points?.toLocaleString() ?? "?"}) - {scene.dense_report.status}.
            {scene.dense_reason ? " " + scene.dense_reason : ""}
          </div>
        )}
        {scene.mono_depth && scene.mono_depth.status !== "disabled" && (
          <div className={"hint small " + (scene.mono_depth.status === "ok" ? "" : "muted")}>
            <b>Hypothesis layer:</b>{" "}
            {scene.mono_depth.status === "ok"
              ? `${scene.mono_depth.points?.toLocaleString() ?? 0} Depth Anything V2 points in unseen regions, ${scene.mono_depth.fitted_views ?? 0} view(s) fitted.`
              : scene.mono_depth.reason || scene.mono_depth.status}
            {" "}Scale is {scene.mono_depth.scale_status ?? "relative"}; georeferenced:{" "}
            {String(scene.mono_depth.georeferenced ?? false)}. Never merged into the reconstruction.
          </div>
        )}
        {scene.mapanything && scene.mapanything.status !== "disabled" && (
          <div className={"hint small " + (scene.mapanything.status === "ok" ? "" : "muted")}>
            <b>MapAnything:</b> 
            {scene.mapanything.status === "ok"
              ? (scene.mapanything.points?.toLocaleString() ?? 0) +
                " predicted points" +
                (scene.mapanything.alignment?.rms_relative != null
                  ? ", camera fit error " +
                    (100 * scene.mapanything.alignment.rms_relative).toFixed(2) +
                    " % of the camera span."
                  : ".")
              : scene.mapanything.reason || scene.mapanything.status}
            {" "}Scale is {scene.mapanything.scale_status ?? "unverified"}; georeferenced:{" "}
            {String(scene.mapanything.georeferenced ?? false)}. A prediction, not a measurement.
          </div>
        )}
        {scene.ptv3 && scene.ptv3.status !== "disabled" && (
          <div className={"hint small " + (scene.ptv3.status === "ok" ? "" : "muted")}>
            <b>PTv3 labels:</b> 
            {scene.ptv3.status === "ok"
              ? (scene.ptv3.points_labelled?.toLocaleString() ?? 0) +
                " points labelled with " + (scene.ptv3.domain ?? "ScanNet") + "."
              : scene.ptv3.reason || scene.ptv3.status}
            {scene.ptv3.domain_shift === false
              ? " Fine-tuned railway checkpoint; research-only base licence."
              : " Trained on indoor rooms, so treat every label as a guess; research-only licence."}
          </div>
        )}
        {(scene.unregistered_images?.length ?? 0) > 0 && (
          <div className="alert warn small">{scene.unregistered_images?.length} image(s) failed to register - listed in the run log, not silently dropped.</div>
        )}
      </aside>

      <div className="views">
        <div className="view-block">
          <div className="view-head">
            <span>3D spatial view</span>
            <div className="view-tools">
              <label className="view-tool">
                Point size
                <input type="range" min={0.35} max={2.5} step={0.05} value={pointScale} onChange={(e) => setPointScale(Number(e.target.value))} />
              </label>
              <button className="btn tiny" onClick={() => setDarkBg((v) => !v)}>{darkBg ? "Light bg" : "Dark bg"}</button>
              <button className="btn tiny" onClick={() => setResetSignal((n) => n + 1)}>Reset view</button>
            </div>
          </div>
          <div style={{display:'flex',gap:6,padding:'6px 8px',borderBottom:'1px solid #2a2f36',flexWrap:'wrap'}}>
            {([
              ['pointcloud','Point Cloud'],
              ['mesh','Mesh'],
              ['camera','Camera Geometry'],
              ['semantic','Semantic 3D'],
              ['gaussian','Gaussian Splatting'],
            ] as const).map(([k,label]) => (
              <button key={k} className={"btn tiny" + (mode===k?" primary":"")} onClick={() => {
                setMode(k);
                const hasPtv3 = scene.ptv3?.status === 'ok';
                if (k==='pointcloud') setLayers(l=>({...l, points:true, mesh:false, cameras:false, objects:false, ptv3:false, mapanything:false, mono:false}));
                if (k==='mesh') setLayers(l=>({...l, points:false, mesh:true, cameras:false, objects:false, ptv3:false, mapanything:false, mono:false}));
                if (k==='camera') setLayers(l=>({...l, points:true, mesh:false, cameras:true, objects:false, ptv3:false, mapanything:false, mono:false}));
                if (k==='semantic') setLayers(l=>({...l, points:!hasPtv3, mesh:false, cameras:false, objects:true, ptv3:hasPtv3, mapanything:false, mono:false}));
                if (k==='gaussian') setLayers(l=>({...l, points:false, mesh:false, cameras:false, objects:false, ptv3:false, mapanything:false, mono:false}));
              }}>{label}</button>
            ))}
          </div>
          {mode === 'gaussian' ? (
            scene.gaussian_splatting?.status === 'ok' ? (
              <GaussianSplatViewer plyUrl={api.gaussiansPlyUrl(projectId)} meta={scene.gaussian_splatting} scene={scene} resetSignal={resetSignal} />
            ) : (
              <div className="panel" style={{padding:16}}>
                <h3>3D Gaussian Splatting</h3>
                <div>Status: <b>{scene.gaussian_splatting?.status ?? 'not generated'}</b></div>
                <div className="hint">{scene.gaussian_splatting?.reason || 'Run reconstruction with Gaussian Splatting enabled (requires ATLAS_3DGS=1 and gsplat+torch CUDA). No fake splat is shown.'}</div>
              </div>
            )
          ) : mode === 'mesh' && !scene.mesh_ply ? (
            <div className="panel" style={{padding:16}}>
              <h3>Surface Mesh</h3>
              <div>Status: <b>not generated</b></div>
              <div className="hint">No Poisson mesh was generated for this run. Re-run with High or Max preset on a valid dense MVS reconstruction to generate <code>mesh.ply</code>.</div>
            </div>
          ) : (
          <Viewer3D
            scene={scene}
            pointsUrl={pointsUrl}
            monoDepthUrl={monoDepthUrl}
            mapanythingUrl={mapanythingUrl}
            ptv3LabelsUrl={ptv3LabelsUrl}
            projectId={projectId}
            selectedId={selectedId}
            onSelect={setSelectedId}
            layers={layers}
            pointScale={pointScale}
            darkBg={darkBg}
            resetSignal={resetSignal}
          />)}
        </div>
        <div className="view-block map">
          <div className="view-head"><span>Top-down 2D map</span></div>
          <Map2D
            scene={scene}
            pointsUrl={pointsUrl}
            mapanythingUrl={mapanythingUrl}
            selectedId={selectedId}
            onSelect={setSelectedId}
            showCameras={layers.cameras}
            showObjects={layers.objects}
            showMapAnything={layers.mapanything}
          />
        </div>
      </div>

      <aside className="side right">
        <h3>Objects ({scene.objects.length})</h3>
        <input className="input small" placeholder="search class" value={search} onChange={(e) => setSearch(e.target.value)} />
        <div className="objlist">
          {filteredObjects.length === 0 && (
            <div className="hint small">
              No 3D objects. Run detection after a valid reconstruction; observations without geometric support stay
              2D-only and are not listed here.
            </div>
          )}
          {filteredObjects.map((o) => (
            <button
              key={o.id}
              className={"objitem" + (o.id === selectedId ? " selected" : "")}
              onClick={() => setSelectedId(o.id)}
            >
              <span className="dot" style={{ background: classColor(o.class_name) }} />
              <span className="objname">{o.class_name}</span>
              <span className="tiny">{o.observation_count} view(s)</span>
            </button>
          ))}
        </div>

        {selected && (
          <div className="inspector">
            <h3>Inspector</h3>
            <div className="mono tiny id">{selected.id}</div>
            <div className="stat"><span>Class</span><b>{selected.class_name}</b></div>
            <div className="stat"><span>Centre</span><b className="mono">{selected.centroid.map((v) => v.toFixed(4)).join(", ")}</b></div>
            <div className="stat"><span>Detection conf.</span><b>{selected.detection_confidence?.toFixed(3) ?? "-"}</b></div>
            <div className="stat"><span>Identity conf.</span><b>{selected.identity_confidence?.toFixed(3) ?? "-"}</b></div>
            <h4>Source photographs</h4>
            <ul className="obs">
              {selected.observations.map((ob) => (
                <li key={ob.id}>
                  <span className="mono tiny">{ob.image_name}</span>
                  <span className="tiny">{ob.confidence.toFixed(2)} conf · {ob.support_points} pts · {ob.status}</span>
                </li>
              ))}
            </ul>
            <h4>Relationships</h4>
            <ul className="obs">
              {scene.relationships
                .filter((r) => r.subject_id === selected.id || r.object_id === selected.id)
                .slice(0, 12)
                .map((r, i) => (
                  <li key={i}>
                    <span className="tiny">{r.predicate} · {r.distance.toFixed(3)} units (rule: {r.rule})</span>
                  </li>
                ))}
              {scene.relationships.filter((r) => r.subject_id === selected.id || r.object_id === selected.id).length === 0 && (
                <li><span className="tiny">none within threshold</span></li>
              )}
            </ul>
          </div>
        )}
      </aside>
    </div>
  );
}
