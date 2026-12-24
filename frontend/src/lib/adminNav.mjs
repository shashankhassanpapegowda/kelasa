/** Admin console sections. Payroll and the other adminOnly items stay off the sub-admin menu. */

export const ADMIN_NAV = [
  {
    id: "attendance",
    label: "Attendance",
    short: "Attend",
    items: [
      { id: "overview", label: "Overview" },
      { id: "live", label: "Live Map" },
      { id: "mark", label: "Mark Attendance" },
      { id: "corrections", label: "Corrections" },
      { id: "punctuality", label: "Punctuality" },
      { id: "alerts", label: "Alerts" },
      { id: "anomalies", label: "Anomalies" },
      { id: "calendar", label: "Holidays" },
    ],
  },
  {
    id: "people",
    label: "People",
    short: "People",
    items: [
      { id: "team", label: "Team" },
      { id: "timings", label: "Timings" },
      { id: "leave", label: "Leave" },
      { id: "approvals", label: "Approvals" },
      { id: "incomplete", label: "Incomplete profiles" },
      { id: "notices", label: "Notices" },
      { id: "chats", label: "Chats", adminOnly: true },
    ],
  },
  {
    id: "payroll",
    label: "Payroll",
    short: "Pay",
    items: [
      { id: "payrollPrep", label: "Payroll prep" },
      { id: "payroll", label: "Salary slips", adminOnly: true },
    ],
  },
  {
    id: "documents",
    label: "Documents",
    short: "Docs",
    items: [
      { id: "documents", label: "Vault" },
    ],
  },
  {
    id: "settings",
    label: "Settings",
    short: "Setup",
    items: [
      { id: "branches", label: "Branches", adminOnly: true },
      { id: "org", label: "Organisation", adminOnly: true },
      { id: "activity", label: "Activity", adminOnly: true },
      { id: "audit", label: "Audit Log", adminOnly: true },
      { id: "settings", label: "Settings", adminOnly: true },
    ],
  },
];

export function visibleAdminNav(isAdmin) {
  return ADMIN_NAV.map((section) => ({
    ...section,
    items: section.items.filter((item) => isAdmin || !item.adminOnly),
  })).filter((section) => section.items.length > 0);
}
