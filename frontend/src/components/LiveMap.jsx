import { Fragment, useEffect, useMemo, useRef } from "react";
import { MapContainer, TileLayer, Circle, CircleMarker, Polyline, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import MapLegend from "@/components/MapLegend";
import { cleanTrack, displayAccuracy } from "@/lib/trackFilter.mjs";
import { useI18n } from "@/lib/i18n";

// Stable, distinct colour per worker (used for both trail and marker border)
const colorFor = (id = "") => {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) % 360;
  return `hsl(${h}, 72%, 45%)`;
};

function FitOnce({ points }) {
  const map = useMap();
  const done = useRef(false);
  useEffect(() => {
    if (done.current || !points?.length) return;
    if (points.length === 1) {
      map.setView([points[0].lat, points[0].lng], 15);
    } else {
      map.fitBounds(L.latLngBounds(points.map((p) => [p.lat, p.lng])), { padding: [50, 50] });
    }
    done.current = true;
  }, [points, map]);
  return null;
}

export default function LiveMap({ employees = [], branches = [], height = "100%" }) {
  const { t } = useI18n();
  const tracks = useMemo(
    () => employees.map((e) => ({ emp: e, cleaned: cleanTrack(e.trail || []) })),
    [employees],
  );
  const withLoc = tracks.filter(({ emp, cleaned }) => {
    if (emp.lat != null && emp.lng != null) return true;
    return cleaned.points.length > 0;
  });
  const center = withLoc.length
    ? [withLoc[0].emp.lat ?? withLoc[0].cleaned.points[0].lat, withLoc[0].emp.lng ?? withLoc[0].cleaned.points[0].lng]
    : [12.9716, 77.5946];

  const boundsPoints = [];
  let hidden = 0;
  tracks.forEach(({ emp, cleaned }) => {
    hidden += cleaned.hidden;
    if (emp.lat != null && emp.lng != null) boundsPoints.push({ lat: emp.lat, lng: emp.lng });
    cleaned.points.forEach((p) => boundsPoints.push({ lat: p.lat, lng: p.lng }));
  });

  return (
    <div style={{ height, width: "100%" }} className="relative" data-testid="live-map">
      <MapContainer center={center} zoom={13} style={{ height: "100%", width: "100%" }} scrollWheelZoom={true}>
        <TileLayer
          attribution="&copy; OpenStreetMap contributors"
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        {branches.map((b) => (
          <Circle key={b.unit_id} center={[b.lat, b.lng]} radius={b.radius_m}
            pathOptions={{ color: "#0047FF", weight: 1.5, dashArray: "5 5", fillOpacity: 0.06 }}>
            <Tooltip direction="center" opacity={0.9} className="kelasa-map-label">
              <div className="font-mono text-[10px]">{b.name} · {b.radius_m} m</div>
            </Tooltip>
          </Circle>
        ))}

        {tracks.map(({ emp, cleaned }) => {
          if (cleaned.points.length < 2) return null;
          const c = colorFor(emp.user_id);
          const n = cleaned.points.length - 1;
          return cleaned.points.slice(1).map((p, i) => {
            const opacity = 0.15 + 0.7 * ((i + 1) / n);
            const positions = [
              [cleaned.smoothed[i].lat, cleaned.smoothed[i].lng],
              [cleaned.smoothed[i + 1].lat, cleaned.smoothed[i + 1].lng],
            ];
            if (p.gapBefore) {
              return (
                <Polyline
                  key={`${emp.user_id}-gap-${i}`}
                  positions={positions}
                  pathOptions={{ color: "#C2410C", weight: 4, opacity: 0.95, dashArray: "8 8" }}
                >
                  <Tooltip>
                    <div className="font-mono text-[10px]">{t("map.gap", { mins: Math.max(1, Math.round((p.gapSeconds || 0) / 60)) })}</div>
                  </Tooltip>
                </Polyline>
              );
            }
            return (
              <Polyline
                key={`${emp.user_id}-trail-${i}`}
                positions={positions}
                pathOptions={{ color: c, weight: 4, opacity, lineCap: "round" }}
              />
            );
          });
        })}

        {tracks.map(({ emp, cleaned }) => cleaned.points.map((p, i) => {
          const radius = displayAccuracy(p.accuracy);
          if (radius == null) return null;
          return (
            <Circle
              key={`${emp.user_id}-acc-${p.ping_id || i}`}
              center={[p.lat, p.lng]}
              radius={radius}
              pathOptions={{ color: colorFor(emp.user_id), weight: 1, opacity: 0.35, fillOpacity: 0.05 }}
            />
          );
        }))}

        {withLoc.map(({ emp, cleaned }) => {
          const last = cleaned.points[cleaned.points.length - 1];
          const lat = emp.lat ?? last?.lat;
          const lng = emp.lng ?? last?.lng;
          if (lat == null || lng == null) return null;
          const status = emp.outside_zone ? "#FF3B30" : emp.on_break ? "#F5A524" : "#00E676";
          const acc = displayAccuracy(emp.accuracy ?? last?.accuracy);
          return (
            <Fragment key={`${emp.user_id}-marker`}>
            {acc != null && (
              <Circle
                center={[lat, lng]}
                radius={acc}
                pathOptions={{ color: colorFor(emp.user_id), weight: 1, opacity: 0.55, fillOpacity: 0.08 }}
              />
            )}
            <CircleMarker
              center={[lat, lng]}
              radius={9}
              pathOptions={{ color: colorFor(emp.user_id), fillColor: status, fillOpacity: 1, weight: 4 }}
            >
              <Tooltip direction="top" offset={[0, -10]} opacity={1} className="kelasa-map-label">
                <div className="font-mono text-[10px] font-semibold">
                  {emp.name}{emp.outside_zone ? ` · ${t("map.outside")}` : emp.on_break ? ` · ${t("map.onBreak")}` : ""}
                  {emp.accuracy != null ? ` · ${t("map.accuracy", { m: Math.round(emp.accuracy) })}` : ""}
                </div>
              </Tooltip>
            </CircleMarker>
            </Fragment>
          );
        })}

        <FitOnce points={boundsPoints}/>
      </MapContainer>
      <MapLegend hidden={hidden}/>
    </div>
  );
}
