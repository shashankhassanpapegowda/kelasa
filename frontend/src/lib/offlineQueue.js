const DB_NAME = "kelasa-offline-punches";
const STORE = "punches";
const VERSION = 1;

export const PUNCH_PATH = {
  checkin: "/attendance/checkin",
  checkout: "/attendance/checkout",
  break_start: "/attendance/break/start",
  break_end: "/attendance/break/end",
};

function openDb() {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === "undefined") {
      reject(new Error("IndexedDB is not available"));
      return;
    }
    const req = indexedDB.open(DB_NAME, VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE)) db.createObjectStore(STORE, { keyPath: "client_punch_id" });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error || new Error("Could not open the punch queue"));
  });
}

function run(mode, makeRequest) {
  return openDb().then((db) => new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, mode);
    const req = makeRequest(tx.objectStore(STORE));
    let result;
    req.onsuccess = () => { result = req.result; };
    req.onerror = () => reject(req.error || new Error("Punch queue failed"));
    tx.oncomplete = () => resolve(result);
    tx.onerror = () => reject(tx.error || new Error("Punch queue failed"));
    tx.onabort = () => reject(tx.error || new Error("Punch queue aborted"));
  }));
}

export function isNetworkError(err) {
  if (typeof navigator !== "undefined" && navigator.onLine === false) return true;
  if (!err || err.response) return false;
  return true;
}

export async function listPunches() {
  const rows = await run("readonly", (store) => store.getAll());
  return (rows || []).slice().sort((a, b) => String(a.client_timestamp).localeCompare(String(b.client_timestamp))
    || String(a.queued_at).localeCompare(String(b.queued_at)));
}

export function savePunch(item) {
  return run("readwrite", (store) => store.put(item));
}

export function removePunch(clientPunchId) {
  return run("readwrite", (store) => store.delete(clientPunchId));
}

export function newPunchId() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (ch) => {
    const n = Math.floor(Math.random() * 16);
    return (ch === "x" ? n : ((n & 0x3) | 0x8)).toString(16);
  });
}
