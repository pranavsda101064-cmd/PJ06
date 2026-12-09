import { useCallback, useEffect, useMemo, useState } from "react";
import { api, RailDefect, RailInspection, RailInspectionRow, RailVehicle } from "../lib/api";

const SEVERITY_ORDER: Record<string, number> = { critical: 0, major: 1, minor: 2 };
const STATE_LABEL: Record<string, string> = {
  observed: "observed",
  not_detected: "not detected",
  not_covered: "no capture",
  not_assessed: "not assessed",
};

// Operator-recordable defects. Codes and severities come from the same table the
// server validates against, so this list can only shrink, never invent.
const FINDING_OPTIONS: [string, string][] = [
  ["HP-DET", "hanging part"],
  ["SPA-BRK", "broken spring"],
  ["SPA-MIS", "missing spring"],
  ["EMP-BRN", "E.M pad burnt"],
  ["EMP-CNT", "canted E.M pad"],
  ["AC-MIS", "missing axle cover"],
  ["AB-MIS", "missing axle cover bolt"],
  ["DR-OPN", "open or hanging door"],
  ["BB-BNT", "bent brake beam"],
  ["BB-BRK", "broken brake beam"],
  ["WH-DMG", "wheel disc damage"],
];

const SEVERITY_RANK: Record<string, number> = { critical: 0, major: 1, minor: 2 };

function worstSeverity(defects: RailDefect[]): string | null {
  if (defects.length === 0) return null;
  return defects.reduce((worst, d) =>
    (SEVERITY_RANK[d.severity] ?? 9) < (SEVERITY_RANK[worst] ?? 9) ? d.severity : worst,
  defects[0].severity);
}

export default function RailInspector({ projectId, onBack }: { projectId: string; onBack: () => void }) {
  const [rows, setRows] = useState<RailInspectionRow[]>([]);
  const [current, setCurrent] = useState<RailInspection | null>(null);
  const [selectedVehicle, setSelectedVehicle] = useState<string | null>(null);
  const [labelInput, setLabelInput] = useState("");
  const [findingCode, setFindingCode] = useState("HP-DET");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadRows = useCallback(() => {
    api.inspections(projectId).then(setRows).catch(() => setRows([]));
  }, [projectId]);

  useEffect(() => {
    loadRows();
    api
      .inspections(projectId)
      .then((list) => (list[0] ? api.inspection(list[0].id).then(setCurrent) : undefined))
      .catch(() => undefined);
  }, [projectId]);

  const refresh = async (id: string) => {
    setCurrent(await api.inspection(id));
    loadRows();
  };

  const assemble = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const vehicles = labelInput.trim() ? [{ label: labelInput.trim() }] : [];
      const res = await api.createInspection(projectId, vehicles);
      await refresh(res.inspection_id);
      setNotice("Record assembled from the current reconstruction.");
    } catch (e: any) {
      setError(String(e?.message ?? e));
    } finally {
      setBusy(false);
    }
  };

  const addFinding = async () => {
    if (!current) return;
    setBusy(true);
    setError(null);
    try {
      await api.addFinding(current.inspection.id, {
        defect_code: findingCode,
        vehicle_id: selectedVehicle ?? undefined,
        note: "recorded by an examiner",
      });
      await refresh(current.inspection.id);
      setNotice("Finding recorded.");
    } catch (e: any) {
      setError(String(e?.message ?? e));
    } finally {
      setBusy(false);
    }
  };

  const setStatus = async (defectId: string, status: string) => {
    if (!current) return;
    try {
      await api.setDefectStatus(defectId, status);
      await refresh(current.inspection.id);
    } catch (e: any) {
      setError(String(e?.message ?? e));
    }
  };

  const vehicles: RailVehicle[] = current?.vehicles ?? [];
  const active = useMemo(
    () => vehicles.find((v) => v.id === selectedVehicle) ?? vehicles[0] ?? null,
    [vehicles, selectedVehicle]
  );
  const defectCount = vehicles.reduce((n, v) => n + v.defects.length, 0) + (current?.unassigned_defects?.length ?? 0);

  if (!current) {
    return (
      <div className="page">
        <div className="page-head">
          <div>
            <h1>Rolling-stock inspection</h1>
            <div className="rail-sub">
              Turn a finished scan of the train side into an inspection record: vehicles, components, defects and
              alerts, all traceable to the frame that evidenced them.
            </div>
          </div>
          <button className="btn ghost" onClick={onBack}>
            Back to capture
          </button>
        </div>

        <div className="panel">
          <div className="rail-toolbar">
            <input
              className="input"
              placeholder="wagon number (optional, e.g. 22011712349)"
              value={labelInput}
              onChange={(e) => setLabelInput(e.target.value)}
            />
            <button className="btn primary" disabled={busy} onClick={assemble}>
              {busy ? "Assembling…" : "Assemble record"}
            </button>
          </div>
          {error && <div className="alert error">{error}</div>}
          {rows.length > 0 ? (
            <div className="rail-list">
              {rows.map((r) => (
                <button key={r.id} className="rail-row" onClick={() => api.inspection(r.id).then(setCurrent)}>
                  <span className="grow">{r.created_at}</span>
                  <span className="muted">run {(r.run_id ?? "").slice(0, 8)}</span>
                  <span className="muted">scene v{r.scene_version ?? "-"}</span>
                </button>
              ))}
            </div>
          ) : (
            <p className="rail-note">No inspection yet. Reconstruct a capture first, then assemble its record.</p>
          )}
        </div>
      </div>
    );
  }

  const zones = current.summary.zone_coverage ?? {};

  return (
    <div className="page rail">
      <div className="page-head">
        <div>
          <h1>Rolling-stock inspection</h1>
          <div className="rail-sub">
            {current.inspection.project_name ?? "capture"} · assembled {current.inspection.created_at} · scale{" "}
            {current.provenance.scale_status}
          </div>
        </div>
        <div className="rail-toolbar">
          <button className="btn ghost" onClick={onBack}>
            Back to capture
          </button>
          <button className="btn" onClick={assemble} disabled={busy}>
            Re-assemble
          </button>
        </div>
      </div>

      {error && <div className="alert error">{error}</div>}
      {notice && <div className="alert">{notice}</div>}

      <div className="panel">
        <div className="rail-stats">
          <div>
            <span className="label">Vehicles</span>
            <span className="value">{vehicles.length}</span>
          </div>
          <div>
            <span className="label">Defects</span>
            <span className="value">{defectCount}</span>
          </div>
          <div>
            <span className="label">Alerts</span>
            <span className="value">{current.alerts.length}</span>
          </div>
          <div>
            <span className="label">Units</span>
            <span className="value">{current.provenance.units?.replace(/_/g, " ") ?? "relative"}</span>
          </div>
        </div>
        <div className="rail-zone-row">
          {["lower", "upper", "undercarriage"].map((z) => (
            <span key={z} className="tag">
              {z}: {zones[z] ? "evidence" : "not captured"}
            </span>
          ))}
        </div>
        {current.alerts.length > 0 && (
          <div className="rail-alerts">
            {current.alerts.map((a) => (
              <div key={a.id} className="rail-alert">
                <span className="rail-channel">{a.channel}</span>
                <span>{a.message}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="rail-cols">
        <div className="panel">
          <h3 style={{ marginTop: 0 }}>Vehicles</h3>
          <div className="rail-list">
            {vehicles.map((v) => {
              const worst = worstSeverity(v.defects);
              return (
                <button
                  key={v.id}
                  className={"rail-row" + (active?.id === v.id ? " selected" : "")}
                  onClick={() => setSelectedVehicle(v.id)}
                >
                  <span className="grow mono">{v.label ?? "(unlabelled)"}</span>
                  {worst && <span className={"rail-sev sev-" + worst}>{worst}</span>}
                </button>
              );
            })}
            {vehicles.length === 0 && <p className="rail-empty">No vehicles recorded.</p>}
          </div>

          <h3>Record a finding</h3>
          <div className="rail-toolbar">
            <select className="input" value={findingCode} onChange={(e) => setFindingCode(e.target.value)}>
              {FINDING_OPTIONS.map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </select>
            <button className="btn" onClick={addFinding} disabled={busy}>
              Add
            </button>
          </div>
          <p className="rail-note">
            Findings are stored with source “examiner” and raise an alert when the defect is major or critical.
          </p>
        </div>

        <div className="panel">
          {active ? (
            <>
              <div className="rail-kv">
                <div>
                  <span className="label">Wagon number</span>
                  <span className="value mono">{active.label ?? "—"}</span>
                </div>
                <div>
                  <span className="label">Type</span>
                  <span className="value">{active.wagon_type ?? "—"}</span>
                </div>
                <div>
                  <span className="label">Railway</span>
                  <span className="value">{active.owning_railway ?? "—"}</span>
                </div>
                <div>
                  <span className="label">Built</span>
                  <span className="value">{active.year_built ?? "—"}</span>
                </div>
                <div>
                  <span className="label">Frames</span>
                  <span className="value">{active.image_count}</span>
                </div>
                <div>
                  <span className="label">Chainage</span>
                  <span className="value">
                    {active.chainage_start !== null
                      ? active.chainage_start.toFixed(2) + " – " + (active.chainage_end ?? 0).toFixed(2)
                      : "—"}
                  </span>
                </div>
                <div>
                  <span className="label">Number check</span>
                  <span className="value">{active.checksum_state}</span>
                </div>
              </div>

              <h3>Components</h3>
              <div className="rail-components">
                {active.components.map((c) => (
                  <div key={c.code} className="rail-component">
                    <span className={"rail-state state-" + c.state} />
                    <span className="comp-name">{c.name}</span>
                    <span className="muted">{c.zone}</span>
                    <span className="muted">{STATE_LABEL[c.state] ?? c.state}</span>
                    <span className="muted">{c.witness_count > 0 ? c.witness_count + "×" : ""}</span>
                  </div>
                ))}
              </div>
              <p className="rail-note">
                States describe capture evidence, not the physical condition of a part. “Not detected” means nothing
                was recognised in a zone that was photographed; it is not a claim that a part is missing.
              </p>

              <h3>Defects</h3>
              {active.defects.length === 0 ? (
                <p className="rail-empty">No defects recorded for this vehicle.</p>
              ) : (
                <div className="rail-defects">
                  {active.defects.map((d) => (
                    <div key={d.id} className="rail-defect">
                      <span className={"rail-sev sev-" + d.severity}>{d.severity}</span>
                      <span className="grow rail-defect-name">{d.name}</span>
                      <span className="muted">{d.component_code ?? "—"}</span>
                      <span className="muted">{d.status}</span>
                      {d.evidence_image_id && (
                        <a className="btn tiny" href={"/api/images/" + d.evidence_image_id + "/file"} target="_blank" rel="noreferrer">
                          frame
                        </a>
                      )}
                      {d.status !== "repaired" && (
                        <button className="btn tiny" onClick={() => setStatus(d.id, "repaired")}>
                          repaired
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}

              <h3>Export</h3>
              <div className="rail-toolbar">
                <a className="btn" href={api.reportUrl(current.inspection.id, "md")}>
                  Report
                </a>
                <a className="btn" href={api.reportUrl(current.inspection.id, "wagon-csv")}>
                  Wagon register
                </a>
                <a className="btn" href={api.reportUrl(current.inspection.id, "defect-csv")}>
                  Defect list
                </a>
                <a className="btn" href={api.reportUrl(current.inspection.id, "json")}>
                  JSON
                </a>
              </div>
            </>
          ) : (
            <p className="rail-empty">Select a vehicle.</p>
          )}
        </div>
      </div>

      {(current.summary.gaps ?? []).length > 0 && (
        <div className="panel">
          <h3 style={{ marginTop: 0 }}>Not covered by this inspection</h3>
          <ul className="rail-gaps">
            {(current.summary.gaps ?? []).map((g, i) => (
              <li key={i}>{g}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
