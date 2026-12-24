/** Display helpers for the admin payroll-prep, approvals, and punctuality views. */

export function currentMonth(now = new Date()) {
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  return `${year}-${month}`;
}

export function hoursLabel(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return "0";
  return num.toFixed(2).replace(/\.00$/, "");
}

export function approvalKindKey(kind) {
  if (kind === "leave") return "approvals.kind.leave";
  if (kind === "correction") return "approvals.kind.correction";
  if (kind === "bank") return "approvals.kind.bank";
  return "approvals.kind.other";
}

export function missingKey(item) {
  if (item === "face") return "incomplete.face";
  if (item === "bank") return "incomplete.bank";
  if (item === "documents") return "incomplete.documents";
  if (item === "assignment") return "incomplete.assignment";
  return "incomplete.other";
}

export function payrollPrepQuery(month, branch) {
  const params = { month };
  if (branch && branch !== "All") params.branch = branch;
  return params;
}

export function approvalSummary(item, t) {
  if (item?.kind === "leave") {
    const raw = item.type_name || "";
    const type = !raw || raw === "Leave" ? t("approvals.kind.leave") : raw;
    return `${type} ${item.start_date || ""} → ${item.end_date || ""}`.trim();
  }
  return item?.summary || "";
}
