import { useMutation } from "@tanstack/react-query";
import { api } from "../api/client";
import { useAuthedData } from "../hooks";
import { useAppStore } from "../store/useAppStore";

export default function Registry() {
  const { selectedDocumentId } = useAppStore();
  const { adapters } = useAuthedData();
  const matcher = useMutation({
    mutationFn: async () => (await api.get(`/registry/match/${selectedDocumentId}`)).data
  });
  return (
    <div className="grid-2">
      <div className="card">
        <h2>Adapter Registry</h2>
        <p className="muted">Pre-built enterprise adapters with version support and deprecation handling.</p>
        <table className="table">
          <thead>
            <tr>
              <th>Adapter</th>
              <th>Name</th>
              <th>Versions</th>
              <th>Deprecated</th>
            </tr>
          </thead>
          <tbody>
            {(adapters.data || []).map((a: any) => (
              <tr key={a.adapter_id}>
                <td>{a.adapter_id}</td>
                <td>{a.name}</td>
                <td>{(a.supported_versions || []).join(", ")}</td>
                <td>{(a.deprecated_versions || []).join(", ") || "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <h2>Adapter Matching</h2>
        <p className="muted">Run semantic/fuzzy match from extracted document services against adapter catalog.</p>
        <button className="primary" disabled={!selectedDocumentId} onClick={() => matcher.mutate()}>
          Match for Document
        </button>
        <div style={{ marginTop: 10 }}>
          {(matcher.data?.matches || []).map((m: any, idx: number) => (
            <div key={idx} className="card" style={{ marginBottom: 8 }}>
              <div>
                <b>Service:</b> {m.service}
              </div>
              <div className="muted">Top matches:</div>
              {(m.top_matches || []).map((tm: any) => (
                <div key={tm.adapter_id}>
                  {tm.adapter_id} - {(tm.confidence * 100).toFixed(0)}%
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
