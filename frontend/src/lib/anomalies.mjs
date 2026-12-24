/** Display helpers for attendance anomaly alerts. */

export const ANOMALY_TYPES = ["face_mismatch", "out_of_branch", "shared_device"];

/** Opening the Anomalies page lists every matching row; dates stay optional. */
export const DEFAULT_ANOMALY_FILTERS = {
  type: "",
  status: "open",
  branch: "",
  from: "",
  to: "",
};

export function defaultAnomalyFilters() {
  return { ...DEFAULT_ANOMALY_FILTERS };
}

export function anomalyQueryParams(filters = {}) {
  const merged = { ...DEFAULT_ANOMALY_FILTERS, ...filters };
  return Object.fromEntries(Object.entries(merged).filter(([, value]) => value));
}

export function hasAnomalyDateFilter(filters = {}) {
  return Boolean(filters.from || filters.to);
}

export function clearAnomalyDates(filters = {}) {
  return { ...filters, from: "", to: "" };
}

export function anomalyTypeKey(type) {
  if (type === "face_mismatch") return "anomaly.type.face";
  if (type === "out_of_branch") return "anomaly.type.branch";
  if (type === "shared_device") return "anomaly.type.device";
  return "anomaly.type.other";
}

export function anomalyStatusKey(status) {
  return status === "acknowledged" ? "anomaly.status.acked" : "anomaly.status.open";
}

export function openAnomalies(items) {
  return (items || []).filter((item) => item && item.status !== "acknowledged");
}

export function anomalyDetailLine(item, t) {
  const details = item?.details || {};
  const tr = typeof t === "function" ? t : (key, vars) => {
    if (key === "anomaly.detail.face") return `${vars.count} mismatches · flag at ${vars.threshold} on the same day`;
    if (key === "anomaly.detail.branch") return `${vars.metres} m outside ${vars.branch}`;
    if (key === "anomaly.detail.device") return vars.names;
    if (key === "anomaly.detail.deviceCount") return `${vars.count} employees`;
    return key;
  };
  if (item?.type === "face_mismatch") {
    return tr("anomaly.detail.face", { count: details.count || 0, threshold: details.threshold || 2 });
  }
  if (item?.type === "out_of_branch") {
    const branch = details.branch_name || item.site || "branch";
    return tr("anomaly.detail.branch", { metres: details.distance_m ?? "—", branch });
  }
  if (item?.type === "shared_device") {
    const names = (details.employees || []).map((row) => row.name).filter(Boolean);
    if (names.length) return tr("anomaly.detail.device", { names: names.join(", ") });
    const count = details.employee_count || (item.involved_user_ids || []).length || 0;
    return tr("anomaly.detail.deviceCount", { count });
  }
  return item?.summary || "";
}

export function filterAnomalies(items, { type = "", status = "", branch = "", from = "", to = "" } = {}) {
  return (items || []).filter((item) => {
    if (type && item.type !== type) return false;
    if (status && item.status !== status) return false;
    if (branch && item.site !== branch && item.details?.branch_name !== branch
        && !(item.details?.sites || []).includes(branch)) return false;
    if (from && item.date && item.date < from) return false;
    if (to && item.date && item.date > to) return false;
    return true;
  });
}
