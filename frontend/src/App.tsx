import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Navigate, Route, Routes } from "react-router-dom";
import type { AxiosError } from "axios";
import { api, setToken } from "./api/client";
import { useAppStore } from "./store/useAppStore";
import Layout from "./components/Layout";
import Dashboard from "./pages/Dashboard";
import DocumentUpload from "./pages/DocumentUpload";
import Registry from "./pages/Registry";
import ConfigBuilder from "./pages/ConfigBuilder";
import SimulationRunner from "./pages/SimulationRunner";
import Orchestrator from "./pages/Orchestrator";
import AuditLog from "./pages/AuditLog";

export default function App() {
  const [hydrated, setHydrated] = useState(() => useAppStore.persist.hasHydrated());
  useEffect(() => {
    const unsub = useAppStore.persist.onFinishHydration(() => setHydrated(true));
    return unsub;
  }, []);

  const { authToken, setAuth } = useAppStore();
  const [email, setEmail] = useState("admin@hdfc.com");
  const [password, setPassword] = useState("admin123");
  const [tenantName, setTenantName] = useState("Demo Enterprise");
  const [isSignup, setIsSignup] = useState(false);
  const [authError, setAuthError] = useState<string>("");

  const parseAuthError = (err: unknown, fallback: string) => {
    const e = err as AxiosError<{ detail?: string | { msg?: string }[] }>;
    if (!e.response) {
      return e.code === "ERR_NETWORK" || e.message === "Network Error"
        ? "Cannot reach the API. Ensure the backend is running (e.g. http://localhost:8000)."
        : fallback;
    }
    const detail = e.response.data?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail[0]?.msg) return detail[0].msg;
    return fallback;
  };

  const submitAuth = () => {
    setAuthError("");
    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail.includes("@")) {
      setAuthError("Enter a valid email.");
      return;
    }
    if (!password) {
      setAuthError("Password is required.");
      return;
    }
    if (isSignup) {
      if (password.length < 8) {
        setAuthError("Signup password must be at least 8 characters.");
        return;
      }
      if (!tenantName.trim()) {
        setAuthError("Tenant name is required for signup.");
        return;
      }
      signup.mutate();
      return;
    }
    login.mutate();
  };

  const login = useMutation({
    mutationFn: async () => (await api.post("/auth/login", { email: email.trim().toLowerCase(), password })).data,
    onSuccess: (d) => {
      setAuth(d.access_token, { id: d.user_id, role: d.role }, d.tenant_id);
      setToken(d.access_token);
    },
    onError: (err) => setAuthError(parseAuthError(err, "Login failed. Check credentials and try again.")),
  });
  const signup = useMutation({
    mutationFn: async () =>
      (await api.post("/auth/signup", { email: email.trim().toLowerCase(), password, tenant_name: tenantName.trim() })).data,
    onSuccess: (d) => {
      setAuth(d.access_token, { id: d.user_id, role: d.role }, d.tenant_id);
      setToken(d.access_token);
    },
    onError: (err) => {
      setAuthError(parseAuthError(err, "Signup failed. Try another email or login."));
    },
  });

  useEffect(() => {
    if (authToken) setToken(authToken);
  }, [authToken]);

  if (!hydrated) {
    return (
      <div className="app-root" style={{ display: "flex", alignItems: "center", justifyContent: "center", minHeight: "100vh" }}>
        <span className="muted">Loading session…</span>
      </div>
    );
  }

  return (
    <div className="app-root">
      {!authToken ? (
        <div className="auth-shell">
          <header
            className="auth-top-nav"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              maxWidth: 520,
              margin: "0 auto 16px",
              padding: "12px 0",
              borderBottom: "1px solid rgba(255,255,255,0.12)"
            }}
          >
            <span style={{ fontWeight: 700, fontSize: 18 }}>FinSpark</span>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                className={!isSignup ? "primary" : ""}
                style={{ minWidth: 88 }}
                onClick={() => {
                  setIsSignup(false);
                  setAuthError("");
                }}
              >
                Login
              </button>
              <button
                type="button"
                className={isSignup ? "primary" : ""}
                style={{ minWidth: 88 }}
                onClick={() => {
                  setIsSignup(true);
                  setAuthError("");
                }}
              >
                Signup
              </button>
            </div>
          </header>
          <form
            className="card auth-card"
            style={{ maxWidth: 520 }}
            onSubmit={(e) => {
              e.preventDefault();
              submitAuth();
            }}
            noValidate
          >
            <h2 style={{ marginTop: 0, marginBottom: 8 }}>{isSignup ? "Create account" : "Sign in"}</h2>
            <p className="muted">Secure tenant-scoped access for orchestration workflows.</p>
            {isSignup && (
              <input
                name="tenant_name"
                autoComplete="organization"
                value={tenantName}
                onChange={(e) => setTenantName(e.target.value)}
                placeholder="Company / Tenant name"
                style={{ width: "100%", marginBottom: 8 }}
              />
            )}
            <input
              name="email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Email"
              style={{ width: "100%", marginBottom: 8 }}
            />
            <input
              name="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              type="password"
              autoComplete={isSignup ? "new-password" : "current-password"}
              placeholder="Password"
              style={{ width: "100%" }}
            />
            <button
              type="submit"
              className="primary"
              disabled={login.isPending || signup.isPending}
              style={{ marginTop: 10, width: "100%" }}
            >
              {login.isPending || signup.isPending ? "Please wait..." : isSignup ? "Create Account" : "Login"}
            </button>
            {authError ? (
              <div style={{ marginTop: 10, color: "#b91c1c", fontSize: 13 }}>{authError}</div>
            ) : null}
            <div className="muted" style={{ marginTop: 10, fontSize: 13 }}>
              Demo: admin@hdfc.com / admin123
            </div>
          </form>
        </div>
      ) : (
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/home" element={<Dashboard />} />
            <Route path="/upload" element={<DocumentUpload />} />
            <Route path="/registry" element={<Registry />} />
            <Route path="/config" element={<ConfigBuilder />} />
            <Route path="/simulation" element={<SimulationRunner />} />
            <Route path="/orchestrator" element={<Orchestrator />} />
            <Route path="/audit" element={<AuditLog />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      )}
    </div>
  );
}
