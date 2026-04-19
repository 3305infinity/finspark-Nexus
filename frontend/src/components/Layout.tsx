import { useQuery } from "@tanstack/react-query";
import { useAppStore } from "../store/useAppStore";
import { api, setToken } from "../api/client";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

const links = [
  ["/", "Home"],
  ["/upload", "Document Upload"],
  ["/registry", "Registry"],
  ["/config", "Config Builder"],
  ["/simulation", "Simulation"],
  ["/orchestrator", "Orchestrator"],
  ["/audit", "Audit Log"]
];

export default function Layout() {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, tenantId, selectedDocumentId, selectedConfigId, setSelectedDocumentId, setSelectedConfigId, clearAuth } =
    useAppStore();
  const signOut = () => {
    clearAuth();
    setToken(null);
  };
  const role = user?.role ?? null;
  const isHome = location.pathname === "/" || location.pathname === "/home";
  const docs = useQuery({
    queryKey: ["docs"],
    queryFn: async () => (await api.get("/documents")).data,
  });
  const phaseCards = [
    ["/upload", "Parse Requirements"],
    ["/registry", "Match Adapters"],
    ["/config", "Generate Config"],
    ["/simulation", "Simulate and Validate"]
  ];

  if (isHome) {
    return (
      <div className="home-shell">
        <header className="home-nav">
          <div className="home-nav-inner">
            <NavLink to="/" className="home-brand">
              FinSpark
            </NavLink>
            <nav className="home-nav-links">
              <a href="#solution">Features</a>
              <a href="#security">Security</a>
              <a href="#impact">Impact</a>
              <NavLink to="/registry">Architecture</NavLink>
            </nav>
            <div className="home-nav-cta" style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <span className="muted" style={{ fontSize: 13 }}>
                Tenant {tenantId || "-"} | {role || "-"}
              </span>
              <button type="button" className="warn" style={{ fontSize: 13 }} onClick={signOut}>
                Log out
              </button>
              <NavLink to="/upload" className="hero-btn hero-btn-primary">
                Get Started
              </NavLink>
            </div>
          </div>
        </header>
        <main className="home-content">
          <Outlet />
        </main>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">FinSpark Nexus</div>
        <div className="muted" style={{ fontSize: 12, marginBottom: 12 }}>
          Enterprise Integration Orchestration Platform
        </div>
        {links.map(([to, label]) => (
          <NavLink key={to} to={to} className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
            {label}
          </NavLink>
        ))}
      </aside>
      <main className="content">
        <div className="card glass-card" style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div>
            <b>Enterprise Integration Workspace</b>
            <div className="muted" style={{ fontSize: 13 }}>
              Parse {"->"} Match {"->"} Configure {"->"} Simulate {"->"} Deploy
            </div>
          </div>
          <div className="toolbar" style={{ marginBottom: 0 }}>
            <span className="badge">Tenant {tenantId || "-"}</span>
            <span className="badge">Role {role || "-"}</span>
            <button
              type="button"
              className="warn"
              onClick={() => {
                clearAuth();
                setToken(null);
              }}
            >
              Logout
            </button>
          </div>
        </div>

        <div className="card" style={{ marginBottom: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center" }}>
            <div>
              <b>Previous Projects</b>
              <div className="muted" style={{ fontSize: 13 }}>
                Pick a document to load its configs, simulations, and audit history.
              </div>
            </div>
            <button onClick={() => navigate("/upload")} className="primary">
              New Upload
            </button>
          </div>
          <div className="toolbar" style={{ marginTop: 10 }}>
            <select
              value={selectedDocumentId || ""}
              onChange={(e) => {
                const id = Number(e.target.value) || null;
                setSelectedDocumentId(id);
                setSelectedConfigId(null);
              }}
              style={{ minWidth: 280 }}
            >
              <option value="">Select document…</option>
              {(docs.data || []).map((d: any) => (
                <option key={d.id} value={d.id}>
                  #{d.id} · {d.filename} · {d.status}
                </option>
              ))}
            </select>
            <span className="badge">Active Doc: {selectedDocumentId || "-"}</span>
            <span className="badge">Active Config: {selectedConfigId || "-"}</span>
          </div>
        </div>
        {!isHome && (
          <>
            <div className="hero">
              <h2 style={{ marginTop: 0, marginBottom: 8 }}>AI-Assisted Integration Configuration and Orchestration Engine</h2>
              <div className="muted">
                Configure enterprise integrations from intent, not code. Role: <b>{role || "-"}</b> | Tenant: <b>{tenantId || "-"}</b> |
                Document: <b>{selectedDocumentId || "-"}</b> | Config: <b>{selectedConfigId || "-"}</b>
              </div>
            </div>
            <div className="grid-4" style={{ marginBottom: 14 }}>
              {phaseCards.map(([to, phase]) => (
                <NavLink to={to} className="card mini-card" key={phase}>
                  <div className="muted" style={{ fontSize: 12 }}>
                    FLOW
                  </div>
                  <div style={{ fontWeight: 600 }}>{phase}</div>
                </NavLink>
              ))}
            </div>
          </>
        )}
        <Outlet />
      </main>
    </div>
  );
}



