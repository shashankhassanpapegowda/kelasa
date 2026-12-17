import assert from "node:assert/strict";
import test from "node:test";
import { pdfRejection } from "./documentFile.mjs";

test("a PDF file is accepted", () => {
  assert.equal(pdfRejection({ name: "aadhaar.pdf", type: "application/pdf" }), null);
  assert.equal(pdfRejection({ name: "Offer.PDF", type: "" }), null);
});

test("images and other types are rejected before upload", () => {
  assert.equal(pdfRejection({ name: "pan.jpg", type: "image/jpeg" }), "type");
  assert.equal(pdfRejection({ name: "note.webp", type: "image/webp" }), "type");
  assert.equal(pdfRejection({ name: "scan.png", type: "" }), "type");
  assert.equal(pdfRejection({ name: "form.pdf", type: "image/jpeg" }), "type");
  assert.equal(pdfRejection(null), "missing");
});
