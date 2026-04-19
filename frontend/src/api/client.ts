import axios from "axios";
import { useAppStore } from "../store/useAppStore";

const baseURL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export const api = axios.create({ baseURL });

export function setToken(token: string | null) {
  if (!token) delete api.defaults.headers.common.Authorization;
  else api.defaults.headers.common.Authorization = `Bearer ${token}`;
}

api.interceptors.request.use((config) => {
  const token = useAppStore.getState().authToken;
  if (token) {
    config.headers = config.headers ?? {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const reqUrl = String(error?.config?.url ?? "");
    const isAuthAttempt = reqUrl.includes("/auth/login") || reqUrl.includes("/auth/signup");
    // Wrong credentials return 401; do not clear persisted session for that case.
    if (status === 401 && !isAuthAttempt) {
      useAppStore.getState().clearAuth();
      setToken(null);
    }
    return Promise.reject(error);
  }
);
