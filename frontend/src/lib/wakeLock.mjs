// Keeps the screen awake while someone is on duty so the browser keeps
// delivering GPS. Missing API, a denied request, or a hidden tab all
// fall through: tracking continues whenever the page is actually open.

export function startDutyWakeLock(onChange) {
  let stopped = false;
  let sentinel = null;
  const report = (held) => {
    try { onChange?.(held); } catch (e) { /* listener is best-effort */ }
  };
  const supported = typeof navigator !== "undefined" && navigator.wakeLock && typeof navigator.wakeLock.request === "function";
  const hasDocument = typeof document !== "undefined" && typeof document.addEventListener === "function";

  const acquire = async () => {
    if (stopped || !supported) return;
    if (hasDocument && document.visibilityState !== "visible") return;
    try {
      sentinel = await navigator.wakeLock.request("screen");
      report(true);
      sentinel.addEventListener?.("release", () => {
        sentinel = null;
        report(false);
        if (!stopped) acquire();
      });
    } catch (e) {
      report(false);
    }
  };

  const onVisible = () => {
    if (document.visibilityState === "visible") acquire();
  };
  if (hasDocument) document.addEventListener("visibilitychange", onVisible);
  acquire();

  return () => {
    stopped = true;
    if (hasDocument) document.removeEventListener("visibilitychange", onVisible);
    report(false);
    const current = sentinel;
    sentinel = null;
    if (current && typeof current.release === "function") {
      current.release().catch(() => {});
    }
  };
}
