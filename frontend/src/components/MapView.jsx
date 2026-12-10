import { useEffect } from "react";
import { MapContainer, TileLayer, Polyline, CircleMarker, Marker, Popup, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import AuthPhoto from "@/components/AuthPhoto";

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
  const stops = (visits || []).filter((v) => v.lat != null && v.lng != null);
  const points = [...pings, ...stops];
  const center = points.length ? [points[0].lat, points[0].lng] : [12.9716, 77.5946]; // Bengaluru default
  const polyline = pings.map(p => [p.lat, p.lng]);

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
        {polyline.length > 1 && (
          <Polyline positions={polyline} pathOptions={{ color: "#0047FF", weight: 4, opacity: 0.85 }}/>
        )}
        {pings.map((p, i) => {
          const isStart = i === 0;
          const isEnd = i === pings.length - 1 && pings.length > 1;
          const color = isStart ? "#00E676" : isEnd ? "#FF3B30" : "#0047FF";
          const ts = new Date(p.timestamp);
          const label = `${ts.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
          return (
            <CircleMarker
              key={p.ping_id || i}
              center={[p.lat, p.lng]}
              radius={isStart || isEnd ? 8 : 5}
              pathOptions={{ color, fillColor: color, fillOpacity: 1, weight: 2 }}
            >
              <Tooltip direction="top">
                <div className="font-mono text-xs">
                  {isStart ? "Start · " : isEnd ? "End · " : ""}{label}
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
                    <AuthPhoto path={v.photo_path} alt={v.place_name} className="w-full h-20 object-cover" fallback={<div className="w-full h-16 bg-secondary"/>}/>
                  </button>
                )}
              </div>
            </Popup>
          </Marker>
        ))}
        <FitBounds points={points}/>
      </MapContainer>
    </div>
  );
}
