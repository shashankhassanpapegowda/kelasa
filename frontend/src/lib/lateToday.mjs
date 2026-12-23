/** Format how late someone is: "12 min late" / "1h 05m late". */
export function lateParts(mins) {
  const n = Math.max(0, Math.floor(Number(mins) || 0));
  if (n < 60) return { hours: 0, minutes: n, padded: String(n).padStart(2, "0") };
  return { hours: Math.floor(n / 60), minutes: n % 60, padded: String(n % 60).padStart(2, "0") };
}

export function lateLabel(mins, t) {
  const parts = lateParts(mins);
  if (!parts.hours) return t("late.mins", { mins: parts.minutes });
  return t("late.hours", { hours: parts.hours, mins: parts.padded });
}

export function filterLatePeople(people, branch) {
  const rows = Array.isArray(people) ? people : [];
  if (!branch) return rows;
  return rows.filter((row) => row.branch === branch);
}
