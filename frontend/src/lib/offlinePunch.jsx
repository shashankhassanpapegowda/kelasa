import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, apiErrorMessage } from "@/lib/api";
import { getDeviceId } from "@/lib/deviceId.mjs";
import { isNetworkError, listPunches, newPunchId, PUNCH_PATH, removePunch, savePunch } from "@/lib/offlineQueue";

const OfflinePunchContext = createContext(null);

function punchBody(item, offline) {
  const body = {
    lat: item.lat,
    lng: item.lng,
    accuracy: item.accuracy,
    client_punch_id: item.client_punch_id,
  };
  // The frame always travels. The server keeps the JPEG only when the face check is not clean.
  body.image_b64 = item.image_b64;
  if (offline) {
    body.client_timestamp = item.client_timestamp;
    body.offline_sync = true;
  }
  const deviceId = item.device_id || getDeviceId();
  if (deviceId) body.device_id = deviceId;
  return body;
}

export function OfflinePunchProvider({ children }) {
  const [items, setItems] = useState([]);
  const [syncing, setSyncing] = useState(false);
  const [offline, setOffline] = useState(() => typeof navigator !== "undefined" && navigator.onLine === false);
  const syncingRef = useRef(false);

  const refresh = useCallback(async () => {
    try {
      setItems(await listPunches());
    } catch {
      setItems([]);
    }
  }, []);

  const syncNow = useCallback(async () => {
    if (syncingRef.current) return { synced: 0 };
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      setOffline(true);
      return { synced: 0 };
    }
    syncingRef.current = true;
    setSyncing(true);
    let synced = 0;
    try {
      const queued = await listPunches();
      for (const item of queued) {
        if (typeof navigator !== "undefined" && navigator.onLine === false) {
          setOffline(true);
          await savePunch({ ...item, error: item.error || "No connection" });
          break;
        }
        try {
          await api.post(PUNCH_PATH[item.type], punchBody(item, true), { timeout: 20000 });
          await removePunch(item.client_punch_id);
          synced += 1;
        } catch (err) {
          if (isNetworkError(err)) {
            await savePunch({ ...item, error: apiErrorMessage(err, "No connection") });
            break;
          }
          await savePunch({ ...item, error: apiErrorMessage(err, "Could not sync") });
        }
      }
    } finally {
      syncingRef.current = false;
      setSyncing(false);
      await refresh();
      if (synced > 0 && typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("kelasa-punches-synced", { detail: { synced } }));
      }
    }
    return { synced };
  }, [refresh]);

  useEffect(() => {
    let stop = false;
    refresh().then(() => {
      if (!stop && (typeof navigator === "undefined" || navigator.onLine !== false)) syncNow();
    });
    const onOnline = () => { setOffline(false); syncNow(); };
    const onOffline = () => setOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      stop = true;
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, [refresh, syncNow]);

  const submitPunch = useCallback(async ({ type, lat, lng, accuracy, image_b64 }) => {
    const client_punch_id = newPunchId();
    const client_timestamp = new Date().toISOString();
    const device_id = getDeviceId();
    const queued = {
      client_punch_id,
      client_timestamp,
      type,
      lat,
      lng,
      accuracy,
      image_b64,
      device_id,
      queued_at: new Date().toISOString(),
      error: null,
    };
    const onlineBody = punchBody({ lat, lng, accuracy, image_b64, client_punch_id, device_id }, false);
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      await savePunch(queued);
      await refresh();
      return { queued: true };
    }
    try {
      const res = await api.post(PUNCH_PATH[type], onlineBody, { timeout: 20000 });
      return { queued: false, data: res.data };
    } catch (err) {
      if (!isNetworkError(err)) throw err;
      await savePunch(queued);
      await refresh();
      return { queued: true };
    }
  }, [refresh]);

  const dismiss = useCallback(async (clientPunchId) => {
    await removePunch(clientPunchId);
    await refresh();
  }, [refresh]);

  const value = useMemo(() => ({
    items, syncing, offline, count: items.length, syncNow, submitPunch, dismiss, refresh,
  }), [items, syncing, offline, syncNow, submitPunch, dismiss, refresh]);

  return <OfflinePunchContext.Provider value={value}>{children}</OfflinePunchContext.Provider>;
}

export function useOfflinePunch() {
  const ctx = useContext(OfflinePunchContext);
  if (!ctx) throw new Error("useOfflinePunch must be used inside OfflinePunchProvider");
  return ctx;
}
