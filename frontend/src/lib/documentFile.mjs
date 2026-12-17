/** Client-side gate for the document vault. The server still checks MIME and %PDF bytes. */

export function pdfRejection(file) {
  if (!file) return "missing";
  const type = String(file.type || "").split(";")[0].trim().toLowerCase();
  const name = String(file.name || "").toLowerCase();
  if (type && type !== "application/pdf") return "type";
  if (name && !name.endsWith(".pdf")) return "type";
  if (!type && !name.endsWith(".pdf")) return "type";
  return null;
}
