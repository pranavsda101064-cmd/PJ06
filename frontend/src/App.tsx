import { useEffect, useState } from "react";
import { api, Capabilities, Project } from "./lib/api";
import Dashboard from "./components/Dashboard";
import ProjectView from "./components/ProjectView";
import Explorer from "./components/Explorer";
import RailInspector from "./components/RailInspector";

type View =
  | { kind: "dashboard" }
  | { kind: "project"; id: string }
  | { kind: "explorer"; id: string }
  | { kind: "rail"; id: string };

export default function App() {
  const [view, setView] = useState<View>({ kind: "dashboard" });
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);

  const refresh = () => {
    api.projects().then(setProjects).catch(() => setProjects([]));
  };

  useEffect(() => {
    api.capabilities().then(setCaps).catch(() => setCaps({ error: "API unreachable" }));
    refresh();
  }, []);

  const colmapOk = Boolean(caps?.colmap?.binary);

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand" onClick={() => setView({ kind: "dashboard" })}>
          <span className="brand-mark">ATLAS</span>
          <span className="brand-sub">spatial intelligence</span>
        </div>
        <nav className="crumbs">
          <button className={"crumb" + (view.kind === "dashboard" ? " active" : "")} onClick={() => setView({ kind: "dashboard" })}>
            Environments
          </button>
          {view.kind !== "dashboard" && (
            <>
              <span className="sep">/</span>
              <button className={"crumb" + (view.kind === "project" ? " active" : "")} onClick={() => setView({ kind: "project", id: view.id })}>
                Capture &amp; reconstruct
              </button>
              <span className="sep">/</span>
              <button className={"crumb" + (view.kind === "explorer" ? " active" : "")} onClick={() => setView({ kind: "explorer", id: view.id })}>
                Spatial explorer
              </button>
              <span className="sep">/</span>
              <button className={"crumb" + (view.kind === "rail" ? " active" : "")} onClick={() => setView({ kind: "rail", id: view.id })}>
                Rolling stock
              </button>
            </>
          )}
        </nav>
        <div className="caps">
          <span className={"pill " + (colmapOk ? "ok" : "warn")}>
            COLMAP {caps?.colmap?.dense_cuda ? "CUDA" : colmapOk ? "CPU" : "not found"}
          </span>
          <span className={"pill " + (caps?.mapanything?.available && caps?.mapanything?.allowed ? "ok" : "muted")}>
            MapAnything {caps?.mapanything?.available && caps?.mapanything?.allowed ? "ready" : "off"}
          </span>
          <span className={"pill " + (caps?.detector?.available ? "ok" : "muted")}>
            DINO/SAM2 {caps?.detector?.available && caps?.segmenter?.available ? "ready" : "off"}
          </span>
          <span className={"pill " + (caps?.torch?.cuda_available ? "ok" : "muted")}>
            {caps?.torch?.cuda_available ? "GPU: " + caps?.torch?.device : "CPU"}
          </span>
        </div>
      </header>

      <main className="main">
        {view.kind === "dashboard" && (
          <Dashboard projects={projects} onOpen={(id) => setView({ kind: "project", id })} onChanged={refresh} caps={caps} />
        )}
        {view.kind === "project" && (
          <ProjectView
            projectId={view.id}
            onExplore={() => setView({ kind: "explorer", id: view.id })}
            onRail={() => setView({ kind: "rail", id: view.id })}
            onBack={() => setView({ kind: "dashboard" })}
          />
        )}
        {view.kind === "explorer" && <Explorer projectId={view.id} onBack={() => setView({ kind: "project", id: view.id })} />}
        {view.kind === "rail" && <RailInspector projectId={view.id} onBack={() => setView({ kind: "project", id: view.id })} />}
      </main>
    </div>
  );
}