/** Display helpers for the admin audit log. */

export const AUDIT_CATEGORIES = ["attendance", "leave", "timing", "users", "anomalies"];

export function auditCategoryKey(category) {
  if (AUDIT_CATEGORIES.includes(category)) return `audit.cat.${category}`;
  return "audit.cat.other";
}

export function formatAuditTime(iso, locale) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(locale || undefined, {
    day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

const looksIso = (value) => typeof value === "string" && /^\d{4}-\d{2}-\d{2}T/.test(value);

function prettyChange(value, locale) {
  if (value == null || value === "") return "—";
  if (looksIso(value)) {
    const date = new Date(value);
    if (!Number.isNaN(date.getTime())) {
      return date.toLocaleString(locale || "en-IN", {
        day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata",
      });
    }
  }
  return String(value).replace(/_/g, " ");
}

export function changeLines(changes, locale) {
  if (!changes || typeof changes !== "object") return [];
  return Object.entries(changes).map(([key, value]) => {
    const label = key.replace(/_/g, " ");
    if (value && typeof value === "object" && ("before" in value || "after" in value)) {
      return `${label}: ${prettyChange(value.before, locale)} → ${prettyChange(value.after, locale)}`;
    }
    if (value && typeof value === "object") return `${label}: ${JSON.stringify(value)}`;
    return `${label}: ${prettyChange(value, locale)}`;
  });
}

export function auditPageCount(total, pageSize) {
  const size = Math.max(1, Number(pageSize) || 25);
  return Math.max(1, Math.ceil((Number(total) || 0) / size));
}
