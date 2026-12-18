/**
 * Overview "Left branch area" card.
 *
 * The server keeps one alert open for an outing until the person returns or
 * the shift ends. Acknowledge sets needs_attention false for that alert id.
 * A reload must keep it hidden. A later outing is a new alert id.
 */

export function pendingGeofenceAlerts(alerts) {
  return (alerts || []).filter((a) => a && a.needs_attention);
}

/**
 * Beep and toast only for a breach that still needs attention.
 * `previous` is a Map of alert_id -> escalation_level, or null on the first
 * fetch after the console opens. Opening the app must not toast alerts that
 * were already on screen or already acknowledged.
 */
export function geofenceAlertSignals(previous, alerts) {
  if (!previous) return { fresh: [], escalated: [] };
  const fresh = [];
  const escalated = [];
  for (const a of alerts || []) {
    if (!a?.needs_attention) continue;
    const level = a.escalation_level || 0;
    if (!previous.has(a.alert_id)) fresh.push(a);
    else if (level > (previous.get(a.alert_id) || 0)) escalated.push(a);
  }
  return { fresh, escalated };
}

/**
 * A poll that left before Acknowledge returned can still carry
 * needs_attention true. Hide those ids until this page is closed.
 */
export function hideAcknowledged(alerts, acknowledgedIds) {
  const ids = acknowledgedIds || new Set();
  if (!ids.size) return alerts || [];
  return (alerts || []).map((a) => (
    a && ids.has(a.alert_id) ? { ...a, needs_attention: false } : a
  ));
}
