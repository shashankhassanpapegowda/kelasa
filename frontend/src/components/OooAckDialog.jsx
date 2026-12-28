import { MapContainer, TileLayer, Circle, CircleMarker, Tooltip, useMap } from "react-leaflet";
import { useEffect } from "react";
import L from "leaflet";
import { X } from "@phosphor-icons/react";
import AuthPhoto from "@/components/AuthPhoto";
import { useI18n } from "@/lib/i18n";
import { mapModel, photoPanel } from "@/lib/oooAck.mjs";

function Fit({ points }) {
  const map = useMap();
  useEffect(() => {
    if (!points.length) return;
    if (points.length === 1) map.setView(points[0], 16);
    else map.fitBounds(L.latLngBounds(points), { padding: [28, 28] });
  }, [map, points]);
  return null;
}

export default function OooAckDialog({ alert, role, busy, onClose, onConfirm }) {
  const { t } = useI18n();
  if (!alert) return null;
  const map = mapModel(alert);
  const photo = photoPanel(alert, role);
  const points = [];
  if (map.pin) points.push([map.pin.lat, map.pin.lng]);
  if (map.branch) points.push([map.branch.lat, map.branch.lng]);
  const center = points[0] || [12.9716, 77.5946];

  return (
    <div className="fixed inset-0 z-[80] bg-black/70 grid place-items-center p-4" role="dialog" aria-modal="true" data-testid="ooo-ack-dialog">
      <div className="bg-card border border-border w-full max-w-lg max-h-[90vh] overflow-y-auto">
        <div className="p-4 border-b border-border flex items-start justify-between gap-3">
          <div>
            <div className="label-overline">{t("geo.ackTitle")}</div>
            <div className="text-base font-medium mt-1">{alert.name || alert.user_name}</div>
          </div>
          <button type="button" onClick={onClose} className="p-1 hover:bg-secondary" data-testid="ooo-ack-close" aria-label={t("geo.ackCancel")}>
            <X size={18} weight="bold"/>
          </button>
        </div>
        <div className="p-4 space-y-3">
          <p className="text-sm" data-testid="ooo-ack-distance">
            {t("geo.distance", {
              metres: map.distance_m ?? alert.distance_m ?? "—",
              branch: map.branch?.name || alert.nearest_branch || alert.site || "—",
            })}
          </p>
          {map.address ? (
            <p className="text-xs text-muted-foreground" data-testid="ooo-ack-address">
              {t("geo.address")}: {map.address}
            </p>
          ) : null}
          {map.accuracy != null ? (
            <p className="text-xs font-mono text-muted-foreground" data-testid="ooo-ack-accuracy">
              {t("geo.accuracy", { m: Math.round(Number(map.accuracy)) })}
            </p>
          ) : null}
          {map.hasMap ? (
            <div className="h-56 border border-border" data-testid="ooo-ack-map">
              <MapContainer center={center} zoom={15} style={{ height: "100%", width: "100%" }} scrollWheelZoom={false}>
                <TileLayer
                  attribution="&copy; OpenStreetMap contributors"
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                {map.branch && map.branch.radius_m > 0 && (
                  <Circle
                    center={[map.branch.lat, map.branch.lng]}
                    radius={map.branch.radius_m}
                    pathOptions={{ color: "#0047FF", weight: 1.5, dashArray: "5 5", fillOpacity: 0.06 }}
                  >
                    <Tooltip direction="center" className="kelasa-map-label">
                      <span className="font-mono text-[10px]">{map.branch.name} · {map.branch.radius_m} m</span>
                    </Tooltip>
                  </Circle>
                )}
                {map.branch && (
                  <CircleMarker center={[map.branch.lat, map.branch.lng]} radius={6} pathOptions={{ color: "#0047FF", fillColor: "#0047FF", fillOpacity: 1, weight: 2 }}>
                    <Tooltip><span className="font-mono text-[10px]">{map.branch.name}</span></Tooltip>
                  </CircleMarker>
                )}
                {map.pin && (
                  <CircleMarker center={[map.pin.lat, map.pin.lng]} radius={9} pathOptions={{ color: "#FF3B30", fillColor: "#FF3B30", fillOpacity: 1, weight: 3 }}>
                    <Tooltip><span className="font-mono text-[10px]">{alert.name || alert.user_name}</span></Tooltip>
                  </CircleMarker>
                )}
                <Fit points={points}/>
              </MapContainer>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground" data-testid="ooo-ack-map-missing">{t("geo.mapMissing")}</p>
          )}
          {photo.mode === "photo" && (
            <div data-testid="ooo-ack-photo">
              <div className="text-[10px] label-overline mb-1">{t("geo.photo")}</div>
              <AuthPhoto path={photo.path} title={alert.name || alert.user_name} caption={t("geo.photo")} className="w-full max-h-64 object-contain bg-secondary" alt={t("geo.photo")}
                fallback={<div className="w-full h-32 grid place-items-center text-sm text-muted-foreground">{t("geo.photoMissing")}</div>}/>
            </div>
          )}
          {photo.mode === "missing" && (
            <p className="text-sm text-muted-foreground" data-testid="ooo-ack-photo-missing">{t("geo.photoMissing")}</p>
          )}
          {photo.mode === "expired" && (
            <p className="text-sm text-muted-foreground" data-testid="ooo-ack-photo-expired">{t("geo.photoExpired")}</p>
          )}
        </div>
        <div className="p-4 border-t border-border flex justify-end gap-2">
          <button type="button" onClick={onClose} className="border border-border px-3 py-2 text-sm" data-testid="ooo-ack-cancel">
            {t("geo.ackCancel")}
          </button>
          <button type="button" onClick={onConfirm} disabled={busy} className="bg-foreground text-background px-3 py-2 text-sm disabled:opacity-50" data-testid="ooo-ack-confirm">
            {t("geo.ackConfirm")}
          </button>
        </div>
      </div>
    </div>
  );
}
