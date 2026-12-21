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

export function changeLines(changes) {
  if (!changes || typeof changes !== "object") return [];
  return Object.entries(changes).map(([key, value]) => {
    if (value && typeof value === "object" && ("before" in value || "after" in value)) {
      const before = value.before == null || value.before === "" ? "—" : String(value.before);
      const after = value.after == null || value.after === "" ? "—" : String(value.after);
      return `${key.replace(/_/g, " ")}: ${before} → ${after}`;
    }
    if (value && typeof value === "object") return `${key.replace(/_/g, " ")}: ${JSON.stringify(value)}`;
    return `${key.replace(/_/g, " ")}: ${value == null || value === "" ? "—" : String(value)}`;
  });
}

export function auditPageCount(total, pageSize) {
  const size = Math.max(1, Number(pageSize) || 25);
  return Math.max(1, Math.ceil((Number(total) || 0) / size));
}
