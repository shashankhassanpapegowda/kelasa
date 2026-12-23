import axios from "axios";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";
export const API = `${BACKEND_URL}/api`;
const LEGACY_TOKEN_KEY = "gtg_session_token";

export const clearLegacyToken = () => {
  try { localStorage.removeItem(LEGACY_TOKEN_KEY); } catch { /* storage unavailable */ }
};

clearLegacyToken();

export const api = axios.create({
  baseURL: API,
  withCredentials: true,
});

// Global 401 handler: surface a clean re-login instead of silent failures
let onUnauthorized = null;
export const setUnauthorizedHandler = (fn) => { onUnauthorized = fn; };

api.interceptors.response.use(
  (res) => res,
  (err) => {
    const url = err?.config?.url || "";
    const isAuthAttempt = /\/auth\/(me|login|forgot-password|reset-password|change-password)/.test(url);
    if (err?.response?.status === 401 && !isAuthAttempt) {
      clearLegacyToken();
      if (onUnauthorized) onUnauthorized();
    }
    return Promise.reject(err);
  }
);

export const apiErrorMessage = (err, fallback = "Something went wrong. Please try again.") => {
  const detail = err?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((e) => (e?.msg ? e.msg : JSON.stringify(e))).join(" ");
  if (detail?.msg) return detail.msg;
  return err?.message || fallback;
};
