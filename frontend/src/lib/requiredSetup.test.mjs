import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  adminBypassesSetup,
  iosNeedsInstall,
  pushStepMode,
  setupBlocksAccess,
} from "./requiredSetup.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const read = (rel) => readFileSync(join(here, rel), "utf8");

const employee = {
  role: "employee",
  path: "/dashboard",
  faceEnrolled: false,
  permission: "default",
  subscribed: false,
  ios: false,
  standalone: true,
  pushSupported: true,
  pushConfigured: true,
};

test("requires both face enrolment and a push subscription, then unlocks", () => {
  assert.equal(setupBlocksAccess(employee), true);
  assert.equal(setupBlocksAccess({ ...employee, faceEnrolled: true }), true);
  assert.equal(setupBlocksAccess({ ...employee, permission: "granted", subscribed: true }), true);
  assert.equal(setupBlocksAccess({
    ...employee,
    faceEnrolled: true,
    permission: "granted",
    subscribed: false,
  }), true);
  assert.equal(setupBlocksAccess({
    ...employee,
    faceEnrolled: true,
    permission: "granted",
    subscribed: true,
  }), false);
});

test("iOS Safari outside the Home Screen app stays blocked and explains the install", () => {
  const ios = {
    ...employee,
    faceEnrolled: true,
    ios: true,
    standalone: false,
    path: "/dashboard",
  };
  assert.equal(iosNeedsInstall(ios), true);
  assert.equal(pushStepMode(ios), "ios");
  assert.equal(setupBlocksAccess(ios), true);
  assert.equal(setupBlocksAccess({ ...ios, permission: "granted", subscribed: true }), true);
  const installed = {
    ...ios,
    standalone: true,
    permission: "granted",
    subscribed: true,
  };
  assert.equal(iosNeedsInstall(installed), false);
  assert.equal(pushStepMode(installed), "ready");
  assert.equal(setupBlocksAccess(installed), false);
});

test("a denied notification permission stays blocked until it is granted and subscribed", () => {
  const denied = { ...employee, faceEnrolled: true, permission: "denied", subscribed: false };
  assert.equal(pushStepMode(denied), "denied");
  assert.equal(setupBlocksAccess(denied), true);
  assert.equal(setupBlocksAccess({ ...denied, permission: "granted", subscribed: false }), true);
  assert.equal(pushStepMode({ ...denied, permission: "granted", subscribed: false }), "prompt");
  assert.equal(setupBlocksAccess({ ...denied, permission: "granted", subscribed: true }), false);
});

test("an admin is not locked out of /admin when web push cannot run", () => {
  const desktop = {
    role: "admin",
    path: "/admin",
    faceEnrolled: false,
    permission: "default",
    subscribed: false,
    ios: false,
    standalone: false,
    pushSupported: false,
    pushConfigured: false,
  };
  assert.equal(adminBypassesSetup(desktop), true);
  assert.equal(setupBlocksAccess(desktop), false);
  assert.equal(setupBlocksAccess({ ...desktop, path: "/admin/reports" }), false);
  assert.equal(setupBlocksAccess({ ...desktop, path: "/dashboard" }), true);
  assert.equal(setupBlocksAccess({
    ...desktop,
    pushSupported: true,
    pushConfigured: false,
    faceEnrolled: true,
  }), false);
  assert.equal(setupBlocksAccess({
    ...desktop,
    pushSupported: true,
    pushConfigured: true,
  }), true);
  assert.equal(setupBlocksAccess({ ...desktop, role: "sub_admin" }), true);
  const iphoneAdmin = {
    ...desktop,
    ios: true,
    standalone: false,
    pushSupported: true,
    pushConfigured: true,
    faceEnrolled: true,
  };
  assert.equal(adminBypassesSetup(iphoneAdmin), false);
  assert.equal(pushStepMode(iphoneAdmin), "ios");
  assert.equal(setupBlocksAccess(iphoneAdmin), true);
});

test("the setup screen is wired in front of the app, in English and Kannada", () => {
  const keys = [
    "setup.kicker",
    "setup.title",
    "setup.body",
    "setup.faceTitle",
    "setup.faceAction",
    "setup.faceDone",
    "setup.pushTitle",
    "setup.pushAction",
    "setup.pushDone",
    "setup.deniedTitle",
    "setup.denied1",
    "setup.denied2",
    "setup.denied3",
    "setup.denied4",
    "setup.checkAgain",
    "setup.iosTitle",
    "setup.ios1",
    "setup.ios2",
    "setup.ios3",
    "setup.ios4",
    "setup.unsupported",
    "setup.backToConsole",
  ];
  const i18n = read("i18n.jsx");
  for (const key of keys) {
    const hits = i18n.split(`"${key}":`).length - 1;
    assert.equal(hits, 2, key);
  }
  assert.match(i18n, /"setup\.ios1": "In Safari, tap Share\."/);
  assert.match(i18n, /"setup\.ios2": "Tap Add to Home Screen, then Add\."/);
  assert.match(i18n, /"setup\.ios3": "Open Kelasa from the Home Screen icon, not from the Safari tab\."/);
  assert.match(i18n, /"setup\.checkAgain": "ಮತ್ತೆ ಪರಿಶೀಲಿಸಿ"/);

  const app = read("../App.js");
  assert.match(app, /<SetupGate>/);
  assert.doesNotMatch(app, /PushPromptBanner/);

  const screen = read("../components/RequiredSetup.jsx");
  assert.match(screen, /\/profile\/me\/face-enroll/);
  assert.match(screen, /Notification\.requestPermission/);
  assert.match(screen, /enablePush/);
  assert.match(screen, /\/push\/status/);
  assert.match(screen, /setup-sign-out/);
  assert.match(screen, /setup-check-again/);
  assert.match(screen, /nav\.signOut/);
});
