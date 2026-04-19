import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import type { AxiosError } from "axios";
import { api } from "../api/client";
import { useAuthedData } from "../hooks";
import { useAppStore } from "../store/useAppStore";
import { Navigate } from "react-router-dom";

type GenerateConfigResponse = {
  config_id?: number;
  yaml?: string;
  field_mappings?: unknown[];
  adapters_json?: unknown[];
  service_order?: string[];
  skipped_optional_services?: string[];
  field_issues?: Array<{
    service_type?: string;
    service?: string;
    missing_required?: string[];
    action?: string;
    reason?: string;
    remediation?: string;
  }>;
};

function parseApiError(err: unknown, fallback: string) {
  const e = err as AxiosError<{
    detail?: string | { msg?: string }[] | { message?: string; field_issues?: GenerateConfigResponse["field_issues"] };
  }>;
  const detail = e.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && !Array.isArray(detail) && "message" in detail) {
    const d = detail as { message?: string; field_issues?: unknown[] };
    const parts = [d.message, Array.isArray(d.field_issues) ? JSON.stringify(d.field_issues, null, 2) : ""].filter(Boolean);
    return parts.join("\n");
  }
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
  return fallback;
}

export default function ConfigBuilder() {
  const { selectedDocumentId, selectedConfigId, setSelectedConfigId, setConfigFieldIssues } = useAppStore();
  const [configName, setConfigName] = useState("Enterprise Auto Config");
  const [secretValue, setSecretValue] = useState("");
  const [vaultRef, setVaultRef] = useState("");
  const [retrievedSecret, setRetrievedSecret] = useState("");
  const [rollbackVersion, setRollbackVersion] = useState(1);
  const [diffV1, setDiffV1] = useState(1);
  const [diffV2, setDiffV2] = useState(2);
  const qc = useQueryClient();
  const { adapters } = useAuthedData();
  const [suggestions, setSuggestions] = useState<any[]>([]);
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [overrideEnabled, setOverrideEnabled] = useState(false);
  const [includeOptional, setIncludeOptional] = useState(false);
  const [skipOptionalWithGaps, setSkipOptionalWithGaps] = useState(true);
  const [suggestError, setSuggestError] = useState<string>("");
  const [suggestWarnings, setSuggestWarnings] = useState<string[]>([]);
  const [fieldIssues, setFieldIssues] = useState<GenerateConfigResponse["field_issues"]>([]);
  const [vaultError, setVaultError] = useState<string>("");

  const adapterOptions = useMemo(() => (adapters.data || []) as any[], [adapters.data]);

  const documentDetail = useQuery({
    queryKey: ["document", selectedDocumentId],
    queryFn: async () => (await api.get(`/documents/${selectedDocumentId}`)).data,
    enabled: !!selectedDocumentId
  });

  useEffect(() => {
    async function load() {
      if (!selectedDocumentId) {
        setSuggestions([]);
        setOverrides({});
        setSuggestError("");
        setSuggestWarnings([]);
        return;
      }
      setSuggestError("");
      setSuggestWarnings([]);
      try {
        const d = (
          await api.get(`/configs/suggest/${selectedDocumentId}`, {
            params: { include_optional: includeOptional }
          })
        ).data;
        setSuggestions(d?.suggestions || []);
        setSuggestWarnings(Array.isArray(d?.warnings) ? d.warnings : []);
        setOverrides({});
      } catch (err) {
        setSuggestions([]);
        setSuggestError(parseApiError(err, "Could not load adapter suggestions."));
      }
    }
    load();
  }, [selectedDocumentId, includeOptional]);

  const generate = useMutation({
    mutationFn: async () =>
      (
        await api.post<GenerateConfigResponse>("/configs/generate", {
          document_id: selectedDocumentId,
          name: configName,
          include_optional: includeOptional,
          skip_optional_with_gaps: skipOptionalWithGaps,
          adapter_overrides: overrideEnabled ? overrides : undefined
        })
      ).data,
    onSuccess: (d: GenerateConfigResponse) => {
      setFieldIssues(d.field_issues || []);
      setConfigFieldIssues(d.field_issues || []);
      const id = d.config_id != null ? Number(d.config_id) : null;
      if (id != null && !Number.isNaN(id)) setSelectedConfigId(id);
      qc.invalidateQueries({ queryKey: ["configs"] });
      qc.invalidateQueries({ queryKey: ["audits"] });
      qc.invalidateQueries({ queryKey: ["document", selectedDocumentId] });
    }
  });
  const approve = useMutation({
    mutationFn: async () => (await api.post(`/configs/${selectedConfigId}/approve`)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["configs"] });
      qc.invalidateQueries({ queryKey: ["audits"] });
    }
  });
  const deploy = useMutation({
    mutationFn: async () => (await api.post(`/configs/${selectedConfigId}/deploy`)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["configs"] });
      qc.invalidateQueries({ queryKey: ["audits"] });
    }
  });
  const snapshot = useMutation({
    mutationFn: async () => (await api.post(`/configs/${selectedConfigId}/snapshot`)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["configs"] });
      qc.invalidateQueries({ queryKey: ["audits"] });
    }
  });
  const snapshots = useMutation({ mutationFn: async () => (await api.get(`/configs/${selectedConfigId}/snapshots`)).data });
  const diff = useMutation({ mutationFn: async () => (await api.get(`/configs/${selectedConfigId}/diff/${diffV1}/${diffV2}`)).data });
  const rollback = useMutation({
    mutationFn: async () => (await api.post(`/configs/${selectedConfigId}/rollback/${rollbackVersion}`)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["configs"] });
      qc.invalidateQueries({ queryKey: ["audits"] });
    }
  });
  const storeSecret = useMutation({
    mutationFn: async () =>
      (await api.post("/vault/store", { service: "integration_bundle", key_name: "api_key", value: secretValue })).data,
    onSuccess: (d: { ok?: boolean; vault_ref?: string; error?: string | null }) => {
      setVaultError("");
      if (d && d.ok === false) {
        setVaultError(d.error || "Vault store failed.");
        return;
      }
      if (d?.vault_ref) setVaultRef(d.vault_ref);
      qc.invalidateQueries({ queryKey: ["audits"] });
    },
    onError: (err) => setVaultError(parseApiError(err, "Vault request failed."))
  });
  const retrieveSecret = useMutation({
    mutationFn: async () => (await api.post("/vault/retrieve", { vault_ref: vaultRef })).data,
    onSuccess: (d: { ok?: boolean; value?: string; error?: string | null }) => {
      setVaultError("");
      if (d && d.ok === false) {
        setVaultError(d.error || "Vault retrieve failed.");
        return;
      }
      setRetrievedSecret(d.value || "");
    },
    onError: (err) => setVaultError(parseApiError(err, "Vault retrieve failed."))
  });

  if (!selectedDocumentId) return <Navigate to="/upload" replace />;

  return (
    <div className="grid-2">
      <div className="card">
        <h2>Auto-Configuration Engine</h2>
        <p className="muted">
          Generate tenant-isolated integration YAML with mappings, hooks, vault refs, and snapshots. Adapters are auto-selected per service; dropdowns are overrides only.
        </p>
        <input value={configName} onChange={(e) => setConfigName(e.target.value)} placeholder="Config name" style={{ marginBottom: 8 }} />
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
          <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={overrideEnabled} onChange={(e) => setOverrideEnabled(e.target.checked)} />
            Enable overrides
          </label>
          <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={includeOptional} onChange={(e) => setIncludeOptional(e.target.checked)} />
            Include optional services
          </label>
          <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={skipOptionalWithGaps} onChange={(e) => setSkipOptionalWithGaps(e.target.checked)} />
            Skip optional services with mapping gaps
          </label>
          <span className="muted">Default: system auto-picks exactly one adapter per service.</span>
        </div>

        {documentDetail.data?.parsed_json?.workflow_dag ? (
          <div className="card" style={{ marginBottom: 12, padding: 12 }}>
            <h4 style={{ marginTop: 0 }}>Workflow (DAG)</h4>
            <pre style={{ fontSize: 12, overflow: "auto", maxHeight: 200 }}>
              {JSON.stringify(documentDetail.data.parsed_json.workflow_dag, null, 2)}
            </pre>
            {documentDetail.data.parsed_json.data_flow?.length ? (
              <div style={{ marginTop: 8 }}>
                <b>Data flow</b>
                <pre style={{ fontSize: 12 }}>{JSON.stringify(documentDetail.data.parsed_json.data_flow, null, 2)}</pre>
              </div>
            ) : null}
          </div>
        ) : null}

        <div style={{ marginBottom: 8 }}>
          <h4 style={{ marginBottom: 6 }}>Suggested Adapter Bundle</h4>
          {suggestError ? (
            <div style={{ marginBottom: 8, color: "#b91c1c", fontSize: 13 }}>{suggestError}</div>
          ) : null}
          {suggestWarnings.length ? (
            <div className="muted" style={{ marginBottom: 8, fontSize: 13 }}>
              {suggestWarnings.join(" ")}
            </div>
          ) : null}
          {!selectedDocumentId ? (
            <div className="muted">Select a document to see auto-selected adapters.</div>
          ) : (suggestions || []).length === 0 ? (
            <div className="muted">No suggestions yet (document may not have detectable services).</div>
          ) : (
            <div style={{ display: "grid", gap: 8 }}>
              {(suggestions || []).map((s: any) => (
                <div key={s.service_type} style={{ display: "grid", gridTemplateColumns: "140px 1fr 180px", gap: 8, alignItems: "center" }}>
                  <div>
                    <b>{s.service}</b>
                    <div className="muted">{s.service_type}</div>
                  </div>
                  <div>
                    <span className={`badge ${s.intent === "mandatory" ? "pill-success" : "pill-warn"}`}>{s.intent || "optional"}</span>{" "}
                    <span className="badge">Auto</span> {s.adapter_id} <span className="muted">({s.version})</span>
                    {s.auth_type ? <span className="muted"> · auth: {s.auth_type}</span> : null}
                    {s.selection ? (
                      <div className="muted" style={{ marginTop: 4, fontSize: 12 }}>
                        score {s.score ?? "-"}% · fields {(s.selection.covered_fields ?? 0)}/{s.selection.source_fields ?? 0} ·
                        auth {s.selection.auth_match ? "ok" : "no"}
                        {s.selection.field_points != null ? (
                          <span>
                            {" "}
                            · breakdown 50+{s.selection.field_points}+{s.selection.auth_points ?? "-"}
                          </span>
                        ) : null}
                      </div>
                    ) : null}
                    {Array.isArray(s.ranked_alternatives) && s.ranked_alternatives.length > 1 ? (
                      <div className="muted" style={{ marginTop: 4, fontSize: 11 }}>
                        Ranked:{" "}
                        {s.ranked_alternatives.map((r: any) => `${r.adapter_id} (${r.score})`).join(" → ")}
                      </div>
                    ) : null}
                  </div>
                  <div>
                    <select
                      disabled={!overrideEnabled}
                      value={overrides[s.service_type] || ""}
                      onChange={(e) =>
                        setOverrides((prev) => {
                          const next = { ...prev };
                          const v = e.target.value;
                          if (!v) delete next[s.service_type];
                          else next[s.service_type] = v;
                          return next;
                        })
                      }
                      style={{ width: "100%" }}
                    >
                      <option value="">{overrideEnabled ? "No override" : "Overrides disabled"}</option>
                      {adapterOptions.map((a: any) => (
                        <option key={a.adapter_id} value={a.adapter_id}>
                          {a.adapter_id}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
        <button
          className="primary"
          style={{ marginLeft: 8 }}
          disabled={!selectedDocumentId || generate.isPending}
          onClick={() => generate.mutate()}
        >
          {generate.isPending ? "Generating…" : "Generate"}
        </button>
        {fieldIssues?.length ? (
          <div style={{ marginBottom: 8, color: "#b91c1c", fontSize: 13 }}>
            {fieldIssues.map((i) => (
              <div key={`${i.service_type}-${(i.missing_required || []).join()}`} style={{ marginBottom: 6 }}>
                <b>{i.service || i.service_type}</b>: missing {(i.missing_required || []).join(", ")}
                {i.reason ? <span className="muted"> — {i.reason}</span> : null}
                {i.remediation ? <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>{i.remediation}</div> : null}
              </div>
            ))}
          </div>
        ) : null}
        {generate.data?.skipped_optional_services?.length ? (
          <div className="muted" style={{ fontSize: 13, marginBottom: 8 }}>
            Skipped optional services (gaps): {generate.data.skipped_optional_services.join(", ")}
          </div>
        ) : null}
        {Array.isArray(generate.data?.adapters_json) && generate.data!.adapters_json!.length > 0 ? (
          <div style={{ marginBottom: 12 }}>
            <h4>Field mappings (per service)</h4>
            <div style={{ display: "grid", gap: 10 }}>
              {(generate.data!.adapters_json as any[]).map((a) => (
                <div key={a.service_type} className="card" style={{ padding: 10 }}>
                  <b>{a.service}</b>{" "}
                  <span className="muted">
                    {a.adapter_id} · intent {a.intent}
                  </span>
                  <table style={{ width: "100%", fontSize: 13, marginTop: 8 }}>
                    <thead>
                      <tr>
                        <th style={{ textAlign: "left" }}>Source</th>
                        <th style={{ textAlign: "left" }}>Target</th>
                        <th style={{ textAlign: "left" }}>Score</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(a.field_mappings || []).map((m: any, idx: number) => (
                        <tr key={idx}>
                          <td>{m.source_field ?? m.source}</td>
                          <td>{m.target_field ?? m.target}</td>
                          <td>{m.confidence ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
            </div>
          </div>
        ) : null}
        {generate.isSuccess && generate.data?.config_id != null ? (
          <div className="muted" style={{ marginTop: 8, fontSize: 13 }}>
            Created config #{generate.data.config_id} — active selection updated.
          </div>
        ) : null}
        {generate.isError ? (
          <div style={{ marginTop: 8, color: "#b91c1c", fontSize: 13 }}>
            {parseApiError(generate.error, "Config generation failed.")}
          </div>
        ) : null}
        <button style={{ marginLeft: 8 }} disabled={!selectedConfigId} onClick={() => snapshot.mutate()}>
          Snapshot
        </button>
        <button className="success" style={{ marginLeft: 8 }} disabled={!selectedConfigId} onClick={() => approve.mutate()}>
          Approve
        </button>
        <button className="warn" style={{ marginLeft: 8 }} disabled={!selectedConfigId} onClick={() => deploy.mutate()}>
          Deploy
        </button>
        <input
          type="number"
          value={rollbackVersion}
          onChange={(e) => setRollbackVersion(Number(e.target.value))}
          style={{ width: 80, marginLeft: 8 }}
        />
        <button disabled={!selectedConfigId} onClick={() => rollback.mutate()}>
          Rollback
        </button>
        <div style={{ marginTop: 8 }}>Config ID: {selectedConfigId || "-"}</div>
        <h4>Generated YAML</h4>
        <pre style={{ maxHeight: 360, overflow: "auto" }}>{generate.data?.yaml || ""}</pre>
      </div>
      <div className="card">
        <h2>Vault + Diff + Snapshot Explorer</h2>
        {vaultError ? (
          <div style={{ marginBottom: 8, color: "#b91c1c", fontSize: 13 }}>{vaultError}</div>
        ) : null}
        <input placeholder="secret value" value={secretValue} onChange={(e) => setSecretValue(e.target.value)} />
        <button style={{ marginLeft: 8 }} onClick={() => storeSecret.mutate()}>
          Store in Vault
        </button>
        <div style={{ marginTop: 8 }}>Vault Ref: {vaultRef || "-"}</div>
        <button disabled={!vaultRef} onClick={() => retrieveSecret.mutate()}>
          Retrieve Secret
        </button>
        <div className="muted">Retrieved: {retrievedSecret ? "********" : "-"}</div>
        <div className="toolbar">
          <button disabled={!selectedConfigId} onClick={() => snapshots.mutate()}>
            Load Snapshots
          </button>
          <input type="number" value={diffV1} onChange={(e) => setDiffV1(Number(e.target.value))} style={{ width: 90 }} />
          <input type="number" value={diffV2} onChange={(e) => setDiffV2(Number(e.target.value))} style={{ width: 90 }} />
          <button disabled={!selectedConfigId} onClick={() => diff.mutate()}>
            Compare Diff
          </button>
        </div>
        <pre style={{ maxHeight: 360, overflow: "auto" }}>
          {JSON.stringify(
            {
              snapshot: snapshot.data,
              approve: approve.data,
              deploy: deploy.data,
              rollback: rollback.data,
              versions: snapshots.data,
              diff: diff.data
            },
            null,
            2
          )}
        </pre>
      </div>
    </div>
  );
}
