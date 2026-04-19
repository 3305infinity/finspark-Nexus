import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useAppStore } from "../store/useAppStore";
import { Navigate } from "react-router-dom";

export default function Orchestrator() {
  const { selectedDocumentId } = useAppStore();
  const [message, setMessage] = useState("Match experian and simulate for this integration");
  const [history, setHistory] = useState<any[]>([]);
  const chat = useMutation({
    mutationFn: async () => (await api.post("/orchestrator/chat", { message, document_id: selectedDocumentId })).data,
    onSuccess: (d) => {
      setHistory((prev) => [{ message, response: d }, ...prev].slice(0, 8));
    }
  });

  if (!selectedDocumentId) return <Navigate to="/upload" replace />;

  return (
    <div className="grid-2">
      <div className="card">
        <h2>AI Orchestrator Console</h2>
        <p className="muted">Intent-driven assistant for adapter selection, deployment actions, and simulation orchestration.</p>
        <textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          rows={4}
          placeholder="Type command or intent"
          style={{ width: "100%" }}
        />
        <div className="toolbar">
          <span className="badge">Document Context: {selectedDocumentId || "-"}</span>
          <button className="primary" onClick={() => chat.mutate()} disabled={!selectedDocumentId}>
            Run Orchestration Intent
          </button>
        </div>
        <pre style={{ maxHeight: 320, overflow: "auto" }}>{JSON.stringify(chat.data || {}, null, 2)}</pre>
      </div>
      <div className="card">
        <h2>Execution Trace</h2>
        <p className="muted">Recent intent invocations and action results for governance visibility.</p>
        {history.map((entry, idx) => (
          <div key={idx} className="timeline-item">
            <div>
              <b>Prompt:</b> {entry.message}
            </div>
            <div>
              <b>Reply:</b> {entry.response?.reply || "-"}
            </div>
            <div className="muted">Steps: {(entry.response?.action_result?.steps || []).join(" -> ") || "none"}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
