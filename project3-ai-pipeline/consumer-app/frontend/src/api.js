// Thin, testable API layer for the ai-consumer-app.
export const KEY_STORAGE = "X-API-Key";

// ---- key storage (spec: localStorage "X-API-Key"); storage can throw in private mode
export function loadKey() {
  try { return window.localStorage.getItem(KEY_STORAGE) || ""; } catch { return ""; }
}
export function saveKey(value, remember) {
  try {
    if (remember && value) window.localStorage.setItem(KEY_STORAGE, value);
    else window.localStorage.removeItem(KEY_STORAGE);
  } catch { /* storage unavailable: key lives in memory only */ }
}

export function parseLabels(text) {
  const seen = new Set();
  return String(text || "")
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s && !seen.has(s.toLowerCase()) && seen.add(s.toLowerCase()));
}

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

// Map HTTP failures to operator-friendly messages.
export function errorFor(status, detail) {
  if (status === 401 || status === 403)
    return "Security Alert: Request blocked due to invalid or missing X-API-Key header.";
  if (status === 429) return "Rate limit reached. Wait a minute and try again.";
  if (status === 422) return `Input rejected: ${detail || "invalid request"}`;
  if (status === 503) return `Service unavailable: ${detail || "engines are starting or the server is misconfigured"}`;
  if (status >= 500) return `Server error (HTTP ${status})${detail ? ": " + detail : ""}`;
  return `Request failed (HTTP ${status})${detail ? ": " + detail : ""}`;
}

function detailText(detail) {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
  return JSON.stringify(detail);
}

export async function apiCall(path, { method = "GET", body, key, fetchImpl = fetch } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (key) headers["X-API-Key"] = key;
  const res = await fetchImpl(path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: "same-origin",
  });
  const type = (res.headers.get("content-type") || "").toLowerCase();
  let data = null;
  if (type.includes("application/json")) {
    try { data = await res.json(); } catch { data = null; }
  }
  if (!res.ok) throw new ApiError(errorFor(res.status, detailText(data && data.detail)), res.status);
  if (data === null) {
    // e.g. a Cloudflare challenge / WAF block page returned as HTML with 200
    throw new ApiError("Unexpected non-JSON response. The request may have been intercepted by the WAF; reload the page and try again.", res.status);
  }
  return data;
}

// The consumer returns {decision:{label,confidence,scores}, route, generation:{text}, ...}.
// Also accept the flat aliases {confidence, classification, response} used by the UI spec.
export function normalizeResult(data) {
  const decision = data.classification || data.decision || null;
  const confidence = typeof data.confidence === "number" ? data.confidence
    : decision && typeof decision.confidence === "number" ? decision.confidence : null;
  const response = typeof data.response === "string" ? data.response
    : data.generation && typeof data.generation.text === "string" ? data.generation.text : "";
  return {
    route: data.route || (decision && decision.label) || "uncertain",
    confidence,
    classification: decision,
    scores: (decision && decision.scores) || {},
    response,
    errors: Array.isArray(data.errors) ? data.errors : [],
    status: data.status || "ok",
    timings: data.timings_ms || {},
    model: decision && decision.model,
  };
}

export function formatPct(value) {
  return typeof value === "number" && Number.isFinite(value) ? `${(value * 100).toFixed(2)}%` : "n/a";
}
