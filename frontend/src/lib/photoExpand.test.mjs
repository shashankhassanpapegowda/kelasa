import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { canExpandStoredPhoto, lightboxCopy } from "./photoExpand.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const read = (name) => readFileSync(join(here, name), "utf8");

const punch = "gtg-attendance/checkin/ada/in.jpg";
const avatar = "gtg-attendance/avatars/ada/a.jpg";
const chat = "gtg-attendance/chat/room/c.jpg";

test("only a super admin can expand a profile or punch photo", () => {
  assert.equal(canExpandStoredPhoto("admin", punch), true);
  assert.equal(canExpandStoredPhoto("admin", avatar), true);
  assert.equal(canExpandStoredPhoto("admin", "gtg-attendance/ooo/ada/gfa.jpg"), true);
  assert.equal(canExpandStoredPhoto("admin", "gtg-attendance/flagged/ada/f.jpg"), true);
  assert.equal(canExpandStoredPhoto("sub_admin", punch), false);
  assert.equal(canExpandStoredPhoto("employee", avatar), false);
  assert.equal(canExpandStoredPhoto(undefined, punch), false);
  assert.equal(canExpandStoredPhoto("admin", chat), false);
  assert.equal(canExpandStoredPhoto("admin", punch, false), false);
  assert.equal(canExpandStoredPhoto("admin", ""), false);
});

test("the lightbox keeps a name and a separate caption", () => {
  assert.deepEqual(lightboxCopy({ title: "Ramya", caption: "Punch photo", alt: "photo" }), {
    title: "Ramya",
    caption: "Punch photo",
  });
  assert.deepEqual(lightboxCopy({ title: "Ramya", caption: "Ramya" }), { title: "Ramya", caption: "" });
  assert.equal(lightboxCopy({ alt: "Punch photo" }).title, "Punch photo");
});

test("thumbnails open one shared lightbox with escape, backdrop, and close", () => {
  const lightbox = read("../components/StoredPhotoLightbox.jsx");
  const photo = read("../components/AuthPhoto.jsx");
  const modal = read("../components/admin/PhotoModal.jsx");
  assert.match(photo, /canExpandStoredPhoto/);
  assert.match(photo, /StoredPhotoLightbox/);
  assert.match(photo, /stored-photo-open/);
  assert.match(lightbox, /Escape/);
  assert.match(lightbox, /stored-photo-lightbox/);
  assert.match(lightbox, /stored-photo-close/);
  assert.match(lightbox, /onClick=\{onClose\}/);
  assert.match(lightbox, /stopPropagation/);
  assert.match(lightbox, /max-h-\[85dvh\]/);
  assert.match(photo, /max-h-\[85dvh\]/);
  assert.match(modal, /StoredPhotoLightbox/);
  assert.match(modal, /expandable=\{false\}/);
});
