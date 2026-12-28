import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const here = dirname(fileURLToPath(import.meta.url));
const read = (rel) => readFileSync(join(here, rel), "utf8");

test("pending bank numbers are masked in the employee profile modal", () => {
  const modal = read("../components/admin/EmployeeProfileModal.jsx");
  assert.match(modal, /maskAccount\(p\.pending_bank\.account_number\)/);
  assert.doesNotMatch(modal, /account: p\.pending_bank\.account_number/);
});

test("sub-admins do not see payroll-details export or correction approve buttons", () => {
  const reports = read("../pages/Reports.jsx");
  assert.match(reports, /isAdmin && \(/);
  assert.match(reports, /download-payroll/);

  const corrections = read("../components/admin/CorrectionsTab.jsx");
  assert.match(corrections, /canDecide/);
  assert.match(corrections, /user\?\.role === "admin"/);

  const approvals = read("../components/admin/ApprovalsTab.jsx");
  assert.match(approvals, /item\.kind !== "correction" \|\| isAdmin/);
});

test("call encryption label describes DTLS-SRTP in English and Kannada", () => {
  const i18n = read("./i18n.jsx");
  assert.match(i18n, /"call.e2ee": "Encrypted \(DTLS-SRTP\)"/);
  assert.match(i18n, /"call.e2ee": "ಎನ್‌ಕ್ರಿಪ್ಟ್ ಆಗಿದೆ \(DTLS-SRTP\)"/);
  assert.doesNotMatch(i18n, /End-to-end encrypted/);
});
