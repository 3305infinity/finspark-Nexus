import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { useAppStore } from "../store/useAppStore";
import { Navigate } from "react-router-dom";
import type { AxiosError } from "axios";
import { useAuthedData } from "../hooks";

function parseApiError(err: unknown, fallback: string) {
  const e = err as AxiosError<{ detail?: string | { msg?: string }[] }>;
  const detail = e.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
  return fallback;
}

export default function SimulationRunner() {
  const { selectedConfigId, selectedDocumentId, configFieldIssues } = useAppStore();
  const qc = useQueryClient();
  const { sims } = useAuthedData();

  const run = useMutation({
    mutationFn: async () =>
      (await api.post("/simulations/run", { config_id: selectedConfigId!, document_id: selectedDocumentId! })).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sims"] });
      qc.invalidateQueries({ queryKey: ["audits"] });
    }
  });

  const compare = useMutation({
    mutationFn: async () => (await api.get(`/simulations/compare/${selectedConfigId}`)).data
  });

  if (!selectedDocumentId) return <Navigate to="/upload" replace />;

  const runDisabled = !selectedConfigId || !selectedDocumentId || run.isPending;
  const noConfig = !selectedConfigId;
  const requiresUserInput = (configFieldIssues || []).some((i) => i.action === "user_input_required");

  return (
    <div className="grid-2">
      <div className="card">
        <h2>Simulation & Testing Framework</h2>
        <p className="muted">
          Generate a config first, then run validation. Uses REST only (no WebSocket).
        </p>
        {noConfig ? (
          <div style={{ marginBottom: 10, color: "#b45309", fontSize: 13 }}>Select or generate a config (Config Builder) before running simulation.</div>
        ) : null}
        {requiresUserInput ? (
          <div style={{ marginBottom: 10, color: "#b91c1c", fontSize: 13 }}>
            Missing required inputs detected. Fix fields in Document Upload / Config Builder before running simulation.
          </div>
        ) : null}
        <button className="primary" disabled={runDisabled || requiresUserInput} onClick={() => run.mutate()}>
          Run Simulation
        </button>
        <button style={{ marginLeft: 8 }} disabled={!selectedConfigId || compare.isPending} onClick={() => compare.mutate()}>
          Compare Version Compatibility
        </button>
        {run.isError ? (
          <div style={{ marginTop: 8, color: "#b91c1c", fontSize: 13 }}>{parseApiError(run.error, "Simulation failed.")}</div>
        ) : null}
        {compare.isError ? (
          <div style={{ marginTop: 8, color: "#b91c1c", fontSize: 13 }}>{parseApiError(compare.error, "Compare failed.")}</div>
        ) : null}
        <h4 style={{ marginTop: 12 }}>Last run response</h4>
        <pre style={{ marginTop: 8 }}>{JSON.stringify(run.data || {}, null, 2)}</pre>
        <pre>{JSON.stringify(compare.data || {}, null, 2)}</pre>
      </div>
      <div className="card">
        <h2>Recent simulation runs (REST)</h2>
        <p className="muted">Refreshes after each successful run.</p>
        {(sims.data || []).length === 0 ? (
          <p className="muted">No runs yet for this document.</p>
        ) : (
          (sims.data || []).map((item: any) => (
            <div key={item.id} className="card" style={{ marginBottom: 8 }}>
              <div>
                Run #{item.id} — <span className={`badge ${item.fail_count > 0 ? "pill-fail" : "pill-success"}`}>{item.status}</span>
              </div>
              <div className="muted">
                pass: {item.pass_count} | fail: {item.fail_count}
              </div>
              <div className="muted">{item.created_at ? new Date(item.created_at).toLocaleString() : ""}</div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
