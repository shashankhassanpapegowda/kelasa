export const APP_TZ = "Asia/Kolkata";

export const fmtTime = (iso, locale) => iso
  ? new Date(iso).toLocaleTimeString(locale || "en-IN", { hour: "2-digit", minute: "2-digit", timeZone: APP_TZ })
  : "—";

export const fmtDate = (iso, locale) => iso
  ? new Date(iso).toLocaleDateString(locale || "en-IN", { day: "2-digit", month: "short", timeZone: APP_TZ })
  : "—";

export const fmtDay = (d, locale) => d
  ? new Date(`${d}T00:00:00+05:30`).toLocaleDateString(locale || "en-IN", { day: "2-digit", month: "short", timeZone: APP_TZ })
  : "—";

export const fmtDuration = (mins, t) => {
  if (mins == null) return "—";
  const h = Math.floor(mins / 60); const m = mins % 60;
  return t ? t("reports.hm", { h, m }) : `${h}h ${m}m`;
};

export const fmtAgo = (iso, t) => {
  if (!iso) return t ? t("live.noPing") : "no ping yet";
  const s = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return t ? t("live.agoS", { s }) : `${s}s ago`;
  if (s < 3600) return t ? t("live.agoM", { m: Math.floor(s / 60) }) : `${Math.floor(s / 60)}m ago`;
  return t ? t("live.agoH", { h: Math.floor(s / 3600) }) : `${Math.floor(s / 3600)}h ago`;
};

export const fmtAcc = (m) => {
  if (m == null) return "";
  if (m < 1000) return `±${Math.round(m)}m`;
  return `±${(m / 1000).toFixed(1)}km`;
};

export const accClass = (m) => {
  if (m == null) return "text-muted-foreground";
  if (m > 200) return "text-danger";
  if (m > 100) return "text-yellow-600";
  return "text-ok-ink";
};

/** Calendar date in India, not the UTC day from toISOString(). */
export const today = () => new Date().toLocaleDateString("en-CA", { timeZone: APP_TZ });

export const monthLabel = (ym, locale) => {
  if (!ym) return "";
  const [year, month] = String(ym).split("-");
  if (!year || !month) return ym;
  return new Date(`${year}-${month}-01T00:00:00+05:30`).toLocaleDateString(locale || "en-IN", {
    month: "long", year: "numeric", timeZone: APP_TZ,
  });
};

export const maskAccount = (number) => {
  const digits = String(number || "").replace(/\s/g, "");
  if (!digits) return "";
  if (digits.length <= 4) return `••••${digits}`;
  return `••••${digits.slice(-4)}`;
};
