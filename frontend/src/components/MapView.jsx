import { useEffect, useMemo } from "react";
import { MapContainer, TileLayer, Polyline, Circle, CircleMarker, Marker, Popup, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import AuthPhoto from "@/components/AuthPhoto";
import MapLegend from "@/components/MapLegend";
import { cleanTrack, displayAccuracy, trackRuns } from "@/lib/trackFilter.mjs";
import { useI18n } from "@/lib/i18n";

// Fix default icon issue
delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png",
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
});

const visitIcon = L.divIcon({
  className: "kelasa-visit-icon",
  html: '<span class="kelasa-visit-pin"></span>',
  iconSize: [18, 18],
  iconAnchor: [9, 18],
  popupAnchor: [0, -16],
});

function FitBounds({ points }) {
  const map = useMap();
  useEffect(() => {
    if (!points?.length) return;
    if (points.length === 1) {
      map.setView([points[0].lat, points[0].lng], 16);
    } else {
      const bounds = L.latLngBounds(points.map(p => [p.lat, p.lng]));
      map.fitBounds(bounds, { padding: [40, 40] });
    }
  }, [points, map]);
  return null;
}

export default function MapView({ pings = [], visits = [], onOpenVisit, height = "100%" }) {
  const { t, locale } = useI18n();
  const cleaned = useMemo(() => cleanTrack(pings), [pings]);
  const { runs, gaps } = useMemo(() => trackRuns(cleaned), [cleaned]);
  const stops = useMemo(() => (visits || []).filter((v) => v.lat != null && v.lng != null), [visits]);
  const points = useMemo(() => [...cleaned.points, ...stops], [cleaned, stops]);
  const center = points.length ? [points[0].lat, points[0].lng] : [12.9716, 77.5946]; // Bengaluru default

  return (
    <div style={{ height, width: "100%" }} className="relative border border-border" data-testid="route-map">
      <MapContainer
        center={center}
        zoom={13}
        style={{ height: "100%", width: "100%" }}
        scrollWheelZoom={true}
      >
        <TileLayer
          attribution='&copy; OpenStreetMap contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {cleaned.points.map((p, i) => {
          const radius = displayAccuracy(p.accuracy);
          if (radius == null) return null;
          return (
            <Circle
              key={`acc-${p.ping_id || i}`}
              center={[p.lat, p.lng]}
              radius={radius}
              pathOptions={{ color: "#0047FF", weight: 1, opacity: 0.45, fillColor: "#0047FF", fillOpacity: 0.08 }}
            />
          );
        })}
        {runs.map((positions, i) => positions.length > 1 && (
          <Polyline key={`run-${i}`} positions={positions} pathOptions={{ color: "#0047FF", weight: 4, opacity: 0.9 }}/>
        ))}
        {gaps.map((gap, i) => (
          <Polyline key={`gap-${i}`} positions={gap.positions} pathOptions={{ color: "#C2410C", weight: 4, opacity: 0.95, dashArray: "8 8" }}>
            <Tooltip>
              <div className="font-mono text-xs">{t("map.gap", { mins: Math.max(1, Math.round((gap.seconds || 0) / 60)) })}</div>
            </Tooltip>
          </Polyline>
        ))}
        {cleaned.points.map((p, i) => {
          const isStart = i === 0;
          const isEnd = i === cleaned.points.length - 1 && cleaned.points.length > 1;
          const color = isStart ? "#00E676" : isEnd ? "#FF3B30" : "#0047FF";
          const ts = new Date(p.timestamp);
          const label = Number.isNaN(ts.getTime()) ? "" : ts.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
          const acc = p.accuracy == null ? "" : t("map.accuracy", { m: Math.round(p.accuracy) });
          return (
            <CircleMarker
              key={p.ping_id || i}
              center={[p.lat, p.lng]}
              radius={isStart || isEnd ? 8 : 5}
              pathOptions={{ color, fillColor: color, fillOpacity: 1, weight: 2 }}
            >
              <Tooltip direction="top">
                <div className="font-mono text-xs">
                  {isStart ? `${t("map.start")} · ` : isEnd ? `${t("map.end")} · ` : ""}{label}
                  {acc ? ` · ${acc}` : ""}
                  {p.gapBefore ? ` · ${t("map.gap", { mins: Math.max(1, Math.round((p.gapSeconds || 0) / 60)) })}` : ""}
                </div>
              </Tooltip>
            </CircleMarker>
          );
        })}
        {stops.map((v) => (
          <Marker key={v.visit_id} position={[v.lat, v.lng]} icon={visitIcon}>
            <Popup>
              <div className="min-w-[150px] max-w-[220px] text-xs" data-testid={`visit-popup-${v.visit_id}`}>
                <div className="font-semibold">{v.place_name}</div>
                <div>{v.purpose === "other" && v.purpose_text ? v.purpose_text : (v.purpose_label || v.purpose)}</div>
                <div className="font-mono mt-0.5">{v.visited_at ? new Date(v.visited_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : ""}</div>
                {v.note && <div className="mt-1">{v.note}</div>}
                {v.photo_path && (
                  <button type="button" onClick={() => onOpenVisit?.(v)} className="mt-1 block w-full" data-testid={`visit-popup-photo-${v.visit_id}`}>
                    <AuthPhoto path={v.photo_path} alt={v.place_name} title={v.place_name} expandable={!onOpenVisit} className="w-full h-20 object-cover" fallback={<div className="w-full h-16 bg-secondary"/>}/>
                  </button>
                )}
              </div>
            </Popup>
          </Marker>
        ))}
        <FitBounds points={points}/>
      </MapContainer>
      <MapLegend hidden={cleaned.hidden}/>
    </div>
  );
}
