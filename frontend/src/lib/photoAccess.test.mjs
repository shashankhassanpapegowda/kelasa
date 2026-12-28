import assert from "node:assert/strict";
import test from "node:test";
import { canViewStoredPhotos, isRestrictedPhotoPath, storedPhotoHidden } from "./photoAccess.mjs";

test("only a super admin can view stored profile and punch photos", () => {
  assert.equal(canViewStoredPhotos("admin"), true);
  assert.equal(canViewStoredPhotos("sub_admin"), false);
  assert.equal(canViewStoredPhotos("employee"), false);
  assert.equal(canViewStoredPhotos(undefined), false);
});

test("profile, punch, visit, alert and flagged paths are restricted", () => {
  for (const path of [
    "gtg-attendance/avatars/emp/a.jpg",
    "gtg-attendance/enrollment/emp/face.jpg",
    "gtg-attendance/checkin/emp/in.jpg",
    "gtg-attendance/checkout/emp/out.jpg",
    "gtg-attendance/break_start/emp/b.jpg",
    "gtg-attendance/break_end/emp/b.jpg",
    "gtg-attendance/visit/emp/v.jpg",
    "gtg-attendance/ooo/emp/gfa_1.jpg",
    "gtg-attendance/flagged/emp/f.jpg",
  ]) {
    assert.equal(isRestrictedPhotoPath(path), true, path);
    assert.equal(storedPhotoHidden("sub_admin", path), true, path);
    assert.equal(storedPhotoHidden("employee", path), true, path);
    assert.equal(storedPhotoHidden("admin", path), false, path);
  }
});

test("chat photos and documents are not hidden by the punch-photo rule", () => {
  assert.equal(storedPhotoHidden("employee", "gtg-attendance/chat/thread/pic.jpg"), false);
  assert.equal(storedPhotoHidden("sub_admin", "gtg-attendance/documents/emp/id.png"), false);
  assert.equal(storedPhotoHidden("employee", ""), false);
});
