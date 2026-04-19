import { useQuery } from "@tanstack/react-query";
import { api } from "./api/client";
import { useAppStore } from "./store/useAppStore";

export function useAuthedData() {
  const { authToken, selectedDocumentId } = useAppStore();
  const dashboard = useQuery({ queryKey: ["dashboard", authToken], queryFn: async () => (await api.get("/tenants/dashboard")).data, enabled: !!authToken });
  const docs = useQuery({ queryKey: ["docs", authToken], queryFn: async () => (await api.get("/documents")).data, enabled: !!authToken });
  const adapters = useQuery({ queryKey: ["adapters", authToken], queryFn: async () => (await api.get("/registry/adapters")).data, enabled: !!authToken });
  const configs = useQuery({
    queryKey: ["configs", authToken, selectedDocumentId],
    queryFn: async () => (await api.get("/configs", { params: { document_id: selectedDocumentId } })).data,
    enabled: !!authToken && !!selectedDocumentId
  });
  const sims = useQuery({
    queryKey: ["sims", authToken, selectedDocumentId],
    queryFn: async () => (await api.get("/simulations", { params: { document_id: selectedDocumentId } })).data,
    enabled: !!authToken && !!selectedDocumentId
  });
  const audits = useQuery({
    queryKey: ["audits", authToken, selectedDocumentId],
    queryFn: async () => (await api.get("/audit", { params: { document_id: selectedDocumentId } })).data,
    enabled: !!authToken && !!selectedDocumentId
  });
  return { dashboard, docs, adapters, configs, sims, audits };
}
