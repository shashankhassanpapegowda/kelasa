import assert from "node:assert/strict";
import test from "node:test";
import { DEVICE_ID_KEY, getDeviceId, isDeviceId } from "./deviceId.mjs";

function memoryStore(initial = {}) {
  const data = { ...initial };
  return {
    getItem: (key) => (key in data ? data[key] : null),
    setItem: (key, value) => { data[key] = String(value); },
    data,
  };
}

test("creates and reuses a stable device id", () => {
  const store = memoryStore();
  const first = getDeviceId(store);
  const second = getDeviceId(store);
  assert.equal(isDeviceId(first), true);
  assert.equal(first, second);
  assert.equal(store.data[DEVICE_ID_KEY], first);
});

test("keeps a previously stored id", () => {
  const store = memoryStore({ [DEVICE_ID_KEY]: "phone-abc-12345" });
  assert.equal(getDeviceId(store), "phone-abc-12345");
});

test("replaces a corrupt stored value", () => {
  const store = memoryStore({ [DEVICE_ID_KEY]: "no" });
  const id = getDeviceId(store);
  assert.equal(isDeviceId(id), true);
  assert.notEqual(id, "no");
});

test("returns null when storage is missing", () => {
  assert.equal(getDeviceId(null), null);
});
