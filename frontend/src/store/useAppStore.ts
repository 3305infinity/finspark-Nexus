import { create } from "zustand";
import { persist } from "zustand/middleware";

type AppState = {
  authToken: string | null;
  tenantId: number | null;
  user: { id: number; role: string } | null;
  selectedDocumentId: number | null;
  selectedConfigId: number | null;
  configFieldIssues: Array<{
    service_type?: string;
    service?: string;
    missing_required?: string[];
    action?: string;
  }>;
  setAuth: (authToken: string, user: { id: number; role: string }, tenantId: number) => void;
  clearAuth: () => void;
  setSelectedDocumentId: (id: number | null) => void;
  setSelectedConfigId: (id: number | null) => void;
  setConfigFieldIssues: (
    issues: Array<{
      service_type?: string;
      service?: string;
      missing_required?: string[];
      action?: string;
    }>,
  ) => void;
};

export const useAppStore = create<AppState>()(
  persist(
    (set) => ({
      authToken: null,
      user: null,
      tenantId: null,
      selectedDocumentId: null,
      selectedConfigId: null,
      configFieldIssues: [],
      setAuth: (authToken, user, tenantId) => set({ authToken, user, tenantId }),
      clearAuth: () => set({ authToken: null, user: null, tenantId: null }),
      setSelectedDocumentId: (id) => set({ selectedDocumentId: id }),
      setSelectedConfigId: (id) => set({ selectedConfigId: id }),
      setConfigFieldIssues: (issues) => set({ configFieldIssues: issues }),
    }),
    {
      name: "finspark-app-store",
      partialize: (s) => ({
        authToken: s.authToken,
        user: s.user,
        tenantId: s.tenantId,
        selectedDocumentId: s.selectedDocumentId,
        selectedConfigId: s.selectedConfigId,
        configFieldIssues: s.configFieldIssues,
      })
    }
  )
);
