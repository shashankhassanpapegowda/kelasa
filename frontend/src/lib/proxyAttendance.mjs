/** Helpers for manager- and delegate-marked attendance. */

export const PROXY_REASONS = ["forgot_phone", "no_smartphone", "other"];
export const PROXY_WINDOW_DAYS = 7;

export const DEFAULT_TZ = "Asia/Kolkata";

export function localToday(now = new Date(), timeZone = DEFAULT_TZ) {
  return now.toLocaleDateString("en-CA", { timeZone });
}

export function shiftDate(iso, days) {
  const date = new Date(`${iso}T00:00:00`);
  date.setDate(date.getDate() + days);
  return date.toLocaleDateString("en-CA");
}

export function hmInZone(value = new Date(), timeZone = DEFAULT_TZ) {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(date);
  const hour = parts.find((part) => part.type === "hour")?.value || "00";
  const minute = parts.find((part) => part.type === "minute")?.value || "00";
  return `${hour}:${minute}`;
}

export function minMarkDate(today, windowDays = PROXY_WINDOW_DAYS) {
  return shiftDate(today, -windowDays);
}

export function dateAllowed(day, today, windowDays = PROXY_WINDOW_DAYS) {
  if (!day || !today) return false;
  if (day > today) return false;
  return day >= minMarkDate(today, windowDays);
}

export function sessionStatus(record) {
  if (!record?.check_in) return "not_in";
  if (record.check_out) return "checked_out";
  return "checked_in";
}

export function filterStaff(staff, { query = "", status = "all", branch = "all" } = {}) {
  const needle = query.trim().toLowerCase();
  return (staff || []).filter((row) => {
    const hay = `${row.name || ""} ${row.email || ""} ${row.site || ""} ${row.department || ""}`.toLowerCase();
    if (needle && !hay.includes(needle)) return false;
    if (status !== "all" && row.status !== status) return false;
    if (branch === "none" && row.site) return false;
    if (branch !== "all" && branch !== "none" && row.site !== branch) return false;
    return true;
  });
}

export function defaultAction(status, date, today) {
  if (status === "checked_in") return "check_out";
  if (date && today && date < today) return "both";
  return "check_in";
}

export function nowHm(now = new Date(), timeZone = DEFAULT_TZ) {
  return hmInZone(now, timeZone);
}

export function reasonKey(reason) {
  if (reason === "forgot_phone") return "proxy.reason.forgot";
  if (reason === "no_smartphone") return "proxy.reason.noPhone";
  return "proxy.reason.other";
}

export function proxyBadgeText(record, t) {
  if (!record?.proxy_marked && !record?.check_in_proxy && !record?.check_out_proxy) return "";
  const name = record.marked_by_name || record.check_out_marked_by_name || record.check_in_marked_by_name || "";
  const reason = t(reasonKey(record.proxy_reason || record.check_out_proxy_reason || record.check_in_proxy_reason));
  return t("proxy.badge", { name, reason });
}

export function canOpenMarkAttendance(user) {
  if (!user) return false;
  if (user.role === "admin" || user.role === "sub_admin") return true;
  return user.role === "employee" && !!user.can_mark_proxy_attendance;
}
