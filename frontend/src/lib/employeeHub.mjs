/** Pure helpers for the employee My Day hub. */

export function formatHours(minutes, t) {
  const mins = Math.max(0, Number(minutes) || 0);
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return t ? t("reports.hm", { h, m }) : `${h}h ${m}m`;
}

export function maskAccount(number) {
  const digits = String(number || "").replace(/\D/g, "");
  if (!digits) return "";
  return `••••${digits.slice(-4)}`;
}

export function unreadPinned(notices = []) {
  return (notices || []).filter((n) => n && n.unread);
}

export function missedPunchVisible(missed) {
  return !!(missed && missed.show_banner !== false && missed.date);
}

export function canRequestCorrection(missed) {
  return missedPunchVisible(missed) && missed.show_action !== false && !["pending", "approved"].includes(missed.status);
}

export function leaveAvailable(balance) {
  if (!balance) return 0;
  if (balance.available == null) return null;
  return Number(balance.available);
}

export function nextHolidayLabel(holiday, locale) {
  if (!holiday?.date) return "";
  const day = new Date(`${holiday.date}T00:00:00`);
  const when = Number.isNaN(day.getTime())
    ? holiday.date
    : day.toLocaleDateString(locale, { day: "2-digit", month: "short" });
  return holiday.name ? `${when} · ${holiday.name}` : when;
}

export function visitNoteOk(note) {
  return String(note || "").trim().length >= 2;
}

export function gpsPayload(pos) {
  if (!pos || pos.lat == null || pos.lng == null) return {};
  return { lat: pos.lat, lng: pos.lng, accuracy: pos.accuracy };
}
