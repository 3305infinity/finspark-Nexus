import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useAuthedData } from "../hooks";
import { useAppStore } from "../store/useAppStore";

export default function DocumentUpload() {
  const [file, setFile] = useState<File | null>(null);
  const { docs } = useAuthedData();
  const { selectedDocumentId, setSelectedDocumentId } = useAppStore();
  const qc = useQueryClient();

  const upload = useMutation({
    mutationFn: async () => {
      if (!file) return null;
      const fd = new FormData();
      fd.append("file", file);
      return (await api.post("/documents/upload", fd, { headers: { "Content-Type": "multipart/form-data" } })).data;
    },
    onSuccess: (d) => {
      if (d?.document_id) setSelectedDocumentId(d.document_id);
      qc.invalidateQueries({ queryKey: ["docs"] });
      qc.invalidateQueries({ queryKey: ["audits"] });
    }
  });

  return (
    <div className="grid-2">
      <div className="card">
        <h2>Requirement Parsing Engine</h2>
        <p className="muted">Upload BRDs/SOWs to trigger NLP document understanding and endpoint extraction.</p>
        <input type="file" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        <button className="primary" style={{ marginLeft: 8 }} disabled={!file} onClick={() => upload.mutate()}>
          Parse and Register
        </button>
        <div style={{ marginTop: 10 }}>
          <span className="badge">Selected Document: {selectedDocumentId || "-"}</span>
        </div>
        <pre style={{ maxHeight: 320, overflow: "auto" }}>{JSON.stringify(upload.data || {}, null, 2)}</pre>
      </div>
      <div className="card">
        <h2>Document Inventory</h2>
        <p className="muted">Tenant-scoped artifacts available for adapter matching and configuration generation.</p>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Filename</th>
              <th>Status</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {(docs.data || []).map((doc: any) => (
              <tr key={doc.id}>
                <td>{doc.id}</td>
                <td>{doc.filename}</td>
                <td>
                  <span className="badge">{doc.status}</span>
                </td>
                <td>
                  <button onClick={() => setSelectedDocumentId(doc.id)}>Use</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
