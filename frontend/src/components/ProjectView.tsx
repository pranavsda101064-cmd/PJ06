import { useCallback, useEffect, useRef, useState } from "react";
import { api, Capabilities, ImageRow, Job, Project, RunSummary } from "../lib/api";

export default function ProjectView({
  projectId,
  onExplore,
  onRail,
  onBack,
}: {
  projectId: string;
  onExplore: () => void;
  onRail: () => void;
  onBack: () => void;
}) {
  const [project, setProject] = useState<Project | null>(null);
  const [images, setImages] = useState<ImageRow[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [preset, setPreset] = useState("max");
  const [matcher, setMatcher] = useState("auto");
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [useMapAnything, setUseMapAnything] = useState(false);
  const [useMonoDepth, setUseMonoDepth] = useState(false);
  const [usePtv3, setUsePtv3] = useState(false);
  const [use3DGS, setUse3DGS] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [prompts, setPrompts] = useState("building, door, window, tree, pole, road, vehicle");
  const [maxFrames, setMaxFrames] = useState(60);
  const fileRef = useRef<HTMLInputElement>(null);
  const videoRef = useRef<HTMLInputElement>(null);
  const pollRef = useRef<number | null>(null);

  const load = useCallback(() => {
    api.project(projectId).then(setProject).catch((e) => setError(String(e.message)));
    api.images(projectId).then(setImages).catch(() => setImages([]));
  }, [projectId]);

  useEffect(() => {
    load();
    api
      .capabilities()
      .then((c) => {
        setCaps(c);
        setUseMapAnything(Boolean(c?.mapanything?.available && c?.mapanything?.allowed));
        setUseMonoDepth(Boolean(c?.mono_depth?.available && c?.mono_depth?.allowed));
        setUsePtv3(Boolean(c?.ptv3?.available && c?.ptv3?.allowed));
        setUse3DGS(Boolean(c?.gaussian_splatting?.available && c?.gaussian_splatting?.allowed));
      })
      .catch(() => undefined);
  }, [load]);

  useEffect(() => {
    if (!job || job.status === "completed" || job.status === "failed" || job.status === "cancelled") return;
    pollRef.current = window.setTimeout(() => {
      api.job(job.id).then(setJob).catch(() => undefined);
    }, 1200);
    return () => {
      if (pollRef.current) window.clearTimeout(pollRef.current);
    };
  }, [job]);

  useEffect(() => {
    if (job && (job.status === "completed" || job.status === "failed")) load();
  }, [job?.status]);

  const upload = async (files: FileList | File[]) => {
    const list = Array.from(files);
    if (list.length === 0) return;
    setError(null);
    try {
      const res = await api.upload(projectId, list);
      if (res.rejected.length) {
        setError("Rejected: " + res.rejected.map((r: any) => r.name + " (" + r.reason + ")").join("; "));
      }
      load();
    } catch (e: any) {
      setError(String(e.message ?? e));
    }
  };

  const uploadVideo = async (file: File) => {
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      const res = await fetch(
        "/api/projects/" + projectId + "/videos?max_frames=" + maxFrames + "&max_size=1600",
        { method: "POST", body: form }
      );
      if (!res.ok) {
        const body = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(body.detail ?? res.statusText);
      }
      const data = await res.json();
      setJob(await api.job(data.job_id));
    } catch (e: any) {
      setError(String(e.message ?? e));
    }
  };

  const startQuality = async () => {
    setError(null);
    try {
      const r = await api.quality(projectId);
      setJob(await api.job(r.job_id));
    } catch (e: any) {
      setError(String(e.message ?? e));
    }
  };

  const startReconstruction = async () => {
    setError(null);
    try {
      const overrides: Record<string, any> = {
        matcher,
        mapanything: useMapAnything ? "on" : "off",
        mono_depth: useMonoDepth ? "on" : "off",
        ptv3: usePtv3 ? "on" : "off",
        gaussian_splatting: use3DGS ? "on" : "off",
      };
      const r = await api.reconstruct(projectId, preset, overrides);
      setJob(await api.job(r.job_id));
    } catch (e: any) {
      setError(String(e.message ?? e));
    }
  };

  const startPerception = async () => {
    setError(null);
    try {
      const list = prompts.split(",").map((p) => p.trim()).filter(Boolean);
      const r = await api.perception(projectId, list);
      setJob(await api.job(r.job_id));
    } catch (e: any) {
      setError(String(e.message ?? e));
    }
  };

  const runs: RunSummary[] = project?.runs ?? [];
  const validRun = runs.find((r) => r.is_valid === 1);
  const summary = project?.metadata?.quality_summary;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <button className="btn ghost" onClick={onBack}>
            &larr; Environments
          </button>
          <h1>{project?.name ?? "Loading..."}</h1>
        </div>
        <div className="row">
          {validRun && (
            <>
              <button className="btn primary" onClick={onExplore}>
                Open spatial explorer
              </button>
              <button className="btn" onClick={onRail}>
                Rolling-stock inspection
              </button>
            </>
          )}
        </div>
      </div>

      {error && <div className="alert error">{error}</div>}

      <section className="panel">
        <h2>1. Capture</h2>
        <div
          className={"dropzone" + (dragging ? " active" : "")}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            upload(e.dataTransfer.files);
          }}
          onClick={() => fileRef.current?.click()}
        >
          <input
            ref={fileRef}
            type="file"
            multiple
            accept=".jpg,.jpeg,.png,.webp,.heic,.heif"
            style={{ display: "none" }}
            onChange={(e) => e.target.files && upload(e.target.files)}
          />
          <b>Drop photographs here</b>
          <span>JPG · PNG · WebP · HEIC. Overlapping views from different positions reconstruct best.</span>
        </div>

        <input
          ref={videoRef}
          type="file"
          accept=".mp4,.mov,.avi,.mkv,.m4v,.webm"
          style={{ display: "none" }}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) uploadVideo(f);
            e.target.value = "";
          }}
        />
        <div className="row">
          <button className="btn" onClick={() => videoRef.current?.click()}>
            Add a video instead
          </button>
          <label className="tiny">
            frames to keep
            <input
              className="input"
              style={{ width: 74, minWidth: 0, marginLeft: 8, padding: "5px 8px" }}
              type="number"
              min={4}
              max={300}
              value={maxFrames}
              onChange={(e) => setMaxFrames(Number(e.target.value) || 60)}
            />
          </label>
        </div>
        <p className="hint">
          The clip is decoded once at reduced resolution, evenly sampled, then filtered for sharpness and duplicates
          before reconstruction. Nothing is decoded at full 4K size on this device.
        </p>

        {summary && (
          <div className={"verdict " + summary.verdict}>
            <div className="verdict-head">
              Capture verdict: <b>{summary.verdict.replace("_", " ")}</b> · {summary.images} images · {summary.usable} clean ·{" "}
              {summary.duplicates} duplicates · {summary.blurry} blurry
            </div>
            {summary.warnings.length > 0 && (
              <ul>
                {summary.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            )}
            {summary.warnings.length === 0 && <div className="ok-note">No structural warnings detected.</div>}
          </div>
        )}

        <div className="row">
          <button className="btn" onClick={startQuality} disabled={images.length === 0}>
            Analyse quality ({images.length} images)
          </button>
        </div>

        {images.length > 0 && (
          <div className="thumbs">
            {images.map((img) => (
              <figure key={img.id} className={"thumb" + (img.flags.length ? " flagged" : "")}>
                <img src={"/api/images/" + img.id + "/thumb"} alt={img.original_name} loading="lazy" />
                <figcaption>
                  <span className="mono">{img.original_name.slice(0, 22)}</span>
                  <span className="tiny">
                    {img.width}x{img.height}
                    {img.blur_score != null ? " · sharp " + img.blur_score.toFixed(0) : ""}
                  </span>
                  {img.flags.length > 0 && <span className="flag">{img.flags.join(", ")}</span>}
                </figcaption>
              </figure>
            ))}
          </div>
        )}
      </section>

      <section className="panel">
        <h2>2. Reconstruct</h2>
        <div className="row">
          <select className="input" value={preset} onChange={(e) => setPreset(e.target.value)}>
            <option value="max">Max (Jetson/GPU) - dense MVS + 3DGS, best quality</option>
            <option value="high">High - large images, dense + mesh</option>
            <option value="standard">Standard - balanced</option>
            <option value="preview">Preview - fast, sparse only</option>
          </select>
          <select className="input" value={matcher} onChange={(e) => setMatcher(e.target.value)}>
            <option value="auto">Matcher: Auto (SIFT)</option>
            <option value="exhaustive">Matcher: Exhaustive SIFT</option>
            <option value="sequential">Matcher: Sequential SIFT</option>
            {caps?.lightglue?.available && (
              <option value="lightglue">Matcher: ALIKED + LightGlue</option>
            )}
          </select>
          <button className="btn primary" onClick={startReconstruction} disabled={images.length < 2}>
            Run reconstruction
          </button>
          <button className="btn" onClick={startPerception} disabled={!validRun}>
            Detect objects
          </button>
        </div>
        <div className="row" style={{ gap: 16, flexWrap: "wrap", marginTop: 8 }}>
          <label className="check">
            <input
              type="checkbox"
              checked={useMapAnything}
              disabled={!caps?.mapanything?.available || !caps?.mapanything?.allowed}
              onChange={(e) => setUseMapAnything(e.target.checked)}
            />
            MapAnything dense 3D {!caps?.mapanything?.available ? "(unavailable)" : !caps?.mapanything?.allowed ? "(ATLAS_MAPANYTHING=0)" : ""}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={useMonoDepth}
              disabled={!caps?.mono_depth?.available || !caps?.mono_depth?.allowed}
              onChange={(e) => setUseMonoDepth(e.target.checked)}
            />
            Depth Anything V2 fill {!caps?.mono_depth?.available ? "(unavailable)" : !caps?.mono_depth?.allowed ? "(ATLAS_MONO_DEPTH=0)" : ""}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={usePtv3}
              disabled={!caps?.ptv3?.available || !caps?.ptv3?.allowed}
              onChange={(e) => setUsePtv3(e.target.checked)}
            />
            PTv3 semantics {!caps?.ptv3?.available ? "(unavailable)" : !caps?.ptv3?.allowed ? "(ATLAS_PTV3=0)" : ""}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={use3DGS}
              disabled={!caps?.gaussian_splatting?.available || !caps?.gaussian_splatting?.allowed}
              onChange={(e) => setUse3DGS(e.target.checked)}
            />
            3D Gaussian Splatting {!caps?.gaussian_splatting?.available ? "(unavailable)" : !caps?.gaussian_splatting?.allowed ? "(ATLAS_3DGS=0)" : ""}
          </label>
        </div>
        {images.length < 2 && (
          <p className="hint">
            Reconstruction is unavailable with {images.length === 0 ? "no images" : "a single image"}: structure from
            motion recovers depth from parallax, so it needs the same object seen from several positions. Walk along the
            wagon side and take 15-40 overlapping photographs, or add a short video below.
          </p>
        )}
        <input className="input" value={prompts} onChange={(e) => setPrompts(e.target.value)} placeholder="object prompts, comma separated" />
        <p className="hint">
          {caps?.detector?.available
            ? "Grounding DINO" + (caps?.segmenter?.available ? " + SAM 2" : "") + " ready for 3D object detection."
            : "Detection needs GroundingDINO/SAM 2 installed on this device. Without them ATLAS reports the missing dependency and produces no objects - it never invents them."}
        </p>

        {job && (
          <div className={"job " + job.status}>
            <div className="job-head">
              <b>{job.kind}</b>
              <span className={"tag " + job.status}>{job.status}</span>
              <span className="mono">{job.progress.toFixed(0)}%</span>
              {(job.status === "running" || job.status === "queued") && (
                <button className="btn tiny" onClick={() => api.cancelJob(job.id)}>
                  Cancel
                </button>
              )}
            </div>
            <div className="bar">
              <div className="bar-fill" style={{ width: job.progress.toFixed(1) + "%" }} />
            </div>
            <div className="job-stage mono">
              {job.stage}: {job.message}
            </div>
            <pre className="log">
              {job.events
                .slice(-14)
                .map((e) => "[" + e.stage + "] " + e.message)
                .join("\n")}
            </pre>
          </div>
        )}
      </section>

      <section className="panel">
        <h2>3. History</h2>
        {runs.length === 0 && <div className="empty">No reconstruction runs yet.</div>}
        <table className="table">
          <tbody>
            {runs.map((r) => (
              <tr key={r.id} className={r.is_valid ? "" : "invalid"}>
                <td>{new Date(r.created_at).toLocaleString()}</td>
                <td>{r.preset}</td>
                <td className={"tag " + r.status}>{r.status}</td>
                <td>
                  {r.images_registered ?? "-"}/{r.images_total ?? "-"} registered
                </td>
                <td>{r.filtered_points ?? "-"} pts</td>
                <td>{r.mean_reprojection_error != null ? r.mean_reprojection_error.toFixed(3) + " px" : "-"}</td>
                <td>{r.duration_s != null ? r.duration_s.toFixed(0) + " s" : "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
