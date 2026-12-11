// Thin typed client for the ATLAS API. Same-origin: the API process serves this bundle.

export type Project = {
  id: string;
  name: string;
  description: string;
  status: string;
  scale_status: string;
  created_at: string;
  updated_at: string;
  image_count?: number;
  metadata?: { quality_summary?: QualitySummary };
  runs?: RunSummary[];
};

export type QualitySummary = {
  images: number;
  usable: number;
  duplicates: number;
  blurry: number;
  low_texture: number;
  warnings: string[];
  verdict: string;
};

export type RunSummary = {
  id: string;
  preset: string;
  status: string;
  stage: string;
  is_valid: number;
  created_at: string;
  finished_at: string | null;
  images_registered?: number | null;
  images_total?: number | null;
  sparse_points?: number | null;
  filtered_points?: number | null;
  mean_reprojection_error?: number | null;
  duration_s?: number | null;
};

export type ImageRow = {
  id: string;
  original_name: string;
  width: number;
  height: number;
  status: string;
  blur_score: number | null;
  texture_score: number | null;
  flags: string[];
  duplicate_of: string | null;
  model: string | null;
  make: string | null;
};

export type JobEvent = { stage: string; progress: number; message: string; level: string; created_at: string };
export type Job = {
  id: string;
  kind: string;
  status: string;
  stage: string;
  progress: number;
  message: string;
  error: string | null;
  events: JobEvent[];
};

export type SceneObject = {
  id: string;
  class_name: string;
  centroid: number[];
  bbox: { min: number[]; max: number[] } | null;
  observation_count: number;
  detection_confidence: number | null;
  identity_confidence: number | null;
  observations: {
    id: string;
    image_name: string;
    label: string;
    confidence: number;
    bbox: number[];
    status: string;
    support_points: number;
  }[];
};

export type Scene = {
  version: number;
  run_id: string;
  coordinate_frame: {
    convention: string;
    origin: string;
    up_axis_estimate: number[];
    up_axis_method: string;
    scale_status: string;
    units: string;
    georeferenced: boolean;
  };
  cameras: {
    image_id: number;
    name: string;
    center: number[];
    rot_c2w: number[][];
    tvec: number[];
    intrinsics?: { fx: number; fy: number; cx: number; cy: number; width: number; height: number; model: string };
  }[];
  points: { count: number; bounds_min: number[]; bounds_max: number[]; extent: number[]; diagonal: number };
  metrics: { images_registered: number; sparse_points: number; mean_reprojection_error: number | null };
  pointcloud?: {
    count: number;
    layout: string;
    binary: string;
    method?: string;
    density_notes?: { sparse_points?: number; interpolated?: number; imprinted?: number } | null;
  };
  objects: SceneObject[];
  relationships: { subject_id: string; predicate: string; object_id: string; distance: number; confidence: number; rule: string }[];
  geometry_source?: string;
  geometry_label?: string;
  dense_status?: string;
  dense_reason?: string;
  dense_report?: { fused_points?: number; min_points?: number; status?: string; binary?: string } | null;
  matcher?: string;
  mono_depth?: {
    status: string;
    reason?: string;
    role?: string;
    georeferenced?: boolean;
    scale_status?: string;
    points?: number;
    fitted_views?: number;
    points_binary?: string | null;
    points_ply?: string | null;
    note?: string;
  } | null;
  mapanything?: {
    status: string;
    reason?: string;
    role?: string;
    georeferenced?: boolean;
    scale_status?: string;
    points?: number;
    points_binary?: string | null;
    points_ply?: string | null;
    alignment?: {
      status?: string;
      scale?: number;
      rms_residual?: number;
      rms_relative?: number;
      note?: string;
    };
    note?: string;
  } | null;
  ptv3?: {
    status: string;
    reason?: string;
    research_only?: boolean;
    domain_shift?: boolean;
    domain?: string;
    points_labelled?: number;
    labels_binary?: string | null;
    points_ply?: string | null;
    note?: string;
  } | null;
  gaussian_splatting?: {
    status: string;
    reason?: string;
    engine?: string;
    model_path?: string | null;
    ply_path?: string | null;
    metrics?: { psnr_mean?: number; ssim_proxy_mean?: number; gaussians?: number; iterations?: number; duration_s?: number };
    report?: { gaussian_count?: number };
    representation?: string;
    is_measured_geometry?: boolean;
  } | null;
  unregistered_images?: string[];
  mesh_ply?: string | null;
  perception?: Record<string, unknown>;
};

// ---------------------------------------------------------------- rail inspection

export type RailComponent = {
  code: string;
  name: string;
  zone: string;
  state: "observed" | "not_detected" | "not_covered" | "not_assessed";
  witness_count: number;
  witnesses: { image_id: string | null; confidence: number | null; label: string }[];
};

export type RailDefect = {
  id: string;
  code: string;
  name: string;
  severity: "critical" | "major" | "minor";
  status: string;
  confidence: number | null;
  component_code: string | null;
  evidence_image_id: string | null;
  evidence: Record<string, any>;
  measurement: Record<string, any>;
};

export type RailVehicle = {
  id: string;
  order_index: number;
  label: string | null;
  label_source: string;
  wagon_type: string | null;
  owning_railway: string | null;
  year_built: string | null;
  serial: string | null;
  check_digit: string | null;
  checksum_state: string;
  chainage_start: number | null;
  chainage_end: number | null;
  image_count: number;
  components: RailComponent[];
  defects: RailDefect[];
};

export type RailInspection = {
  inspection: {
    id: string;
    project_id: string;
    project_name: string | null;
    run_id: string | null;
    scene_version: number | null;
    status: string;
    created_at: string;
  };
  summary: {
    vehicles?: number;
    defects?: number;
    zone_coverage?: Record<string, boolean>;
    gaps?: string[];
    track_frame?: { method: string; linearity: number; axis: number[] } | null;
    datum?: { method: string; offset: number } | null;
  };
  vehicles: RailVehicle[];
  unassigned_defects: RailDefect[];
  alerts: { id: string; message: string; channel: string; status: string }[];
  provenance: Record<string, any>;
};

export type RailInspectionRow = {
  id: string;
  project_id: string;
  run_id: string | null;
  scene_version: number | null;
  status: string;
  created_at: string;
  summary_json: string;
};

export type Capabilities = Record<string, any>;

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? detail;
    } catch {
      /* non-json error body */
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  capabilities: () => req<Capabilities>("/api/capabilities"),
  presets: () => req<Record<string, any>>("/api/presets"),
  projects: () => req<Project[]>("/api/projects"),
  project: (id: string) => req<Project>("/api/projects/" + id),
  createProject: (name: string, description: string) =>
    req<Project>("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description }),
    }),
  upload: (projectId: string, files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f, f.name));
    return req<{ accepted: any[]; rejected: any[]; duplicates: number }>(
      "/api/projects/" + projectId + "/images",
      { method: "POST", body: form }
    );
  },
  images: (projectId: string) => req<ImageRow[]>("/api/projects/" + projectId + "/images"),
  quality: (projectId: string) =>
    req<{ job_id: string }>("/api/projects/" + projectId + "/quality", { method: "POST" }),
  reconstruct: (projectId: string, preset: string, overrides: Record<string, any> = {}) =>
    req<{ job_id: string; run_id: string }>("/api/projects/" + projectId + "/reconstructions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preset, overrides }),
    }),
  perception: (projectId: string, prompts: string[]) =>
    req<{ job_id: string }>("/api/projects/" + projectId + "/perception", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompts, max_images: 12 }),
    }),
  job: (id: string) => req<Job>("/api/jobs/" + id),
  cancelJob: (id: string) => req<{ cancelled: boolean }>("/api/jobs/" + id + "/cancel", { method: "POST" }),
  scene: (projectId: string) => req<Scene>("/api/projects/" + projectId + "/scene"),
  pointsUrl: (projectId: string) => "/api/projects/" + projectId + "/scene/points.bin",
  monoDepthUrl: (projectId: string) => "/api/projects/" + projectId + "/scene/mono_depth.bin",
  mapanythingUrl: (projectId: string) => "/api/projects/" + projectId + "/scene/mapanything.bin",
  ptv3LabelsUrl: (projectId: string) => "/api/projects/" + projectId + "/scene/ptv3_labels.bin",
  gaussiansPlyUrl: (projectId: string) => "/api/projects/" + projectId + "/scene/gaussians.ply",
  gaussiansMeta: (projectId: string) => req<any>("/api/projects/" + projectId + "/scene/gaussians/meta.json"),
  meshUrl: (projectId: string) => "/api/projects/" + projectId + "/scene/mesh.ply",
  models: () => req<any[]>("/api/models"),
  run: (id: string) => req<any>("/api/runs/" + id),
  // rail
  createInspection: (projectId: string, vehicles: { label?: string }[] = []) =>
    req<{ inspection_id: string }>("/api/projects/" + projectId + "/inspections", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ vehicles }),
    }),
  inspections: (projectId: string) => req<RailInspectionRow[]>("/api/projects/" + projectId + "/inspections"),
  inspection: (id: string) => req<RailInspection>("/api/inspections/" + id),
  addFinding: (inspectionId: string, body: { defect_code: string; vehicle_id?: string; note?: string }) =>
    req<{ defect_id: string; severity: string }>("/api/inspections/" + inspectionId + "/findings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  setDefectStatus: (defectId: string, status: string) =>
    req<{ defect_id: string; status: string }>("/api/inspections/defects/" + defectId + "/status", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    }),
  reportUrl: (inspectionId: string, fmt: string) => "/api/inspections/" + inspectionId + "/report." + fmt,
};

export function classColor(label: string): string {
  // Stable palette keyed by class name so 2D and 3D always agree.
  const palette = ["#38bdf8", "#f59e0b", "#a3e635", "#f472b6", "#c084fc", "#fb7185", "#34d399", "#facc15", "#60a5fa", "#f97316"];
  let hash = 0;
  for (let i = 0; i < label.length; i++) hash = (hash * 31 + label.charCodeAt(i)) % 100000;
  return palette[hash % palette.length];
}
