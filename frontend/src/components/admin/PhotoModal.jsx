import StoredPhotoLightbox from "@/components/StoredPhotoLightbox";
import AuthPhoto from "@/components/AuthPhoto";
import { fmtTime, fmtAcc } from "@/lib/format";

/** Punch and visit photos open in the shared full-size lightbox. */
export const PhotoModal = ({ data, onClose }) => {
  if (!data) return null;
  const { record = {}, kind, label, path } = data;
  const title = record.name || record.place_name || label || "";
  const when = kind === "in" ? record.check_in : kind === "out" ? record.check_out : record.visited_at;
  const place = record.place_name && record.place_name !== title ? record.place_name : "";
  const gps = kind === "visit"
    ? [record.lat, record.lng].filter((n) => n != null).map((n) => Number(n).toFixed(5)).join(", ")
    : "";
  const caption = [label, place, when ? fmtTime(when) : "", gps, kind === "visit" ? fmtAcc(record.accuracy) : ""]
    .filter(Boolean)
    .join(" · ");
  return (
    <div data-testid="photo-modal">
      <StoredPhotoLightbox title={title} caption={caption} alt={label || title} onClose={onClose}>
        <AuthPhoto path={path} expandable={false} alt={label || title} className="w-full max-h-[85dvh] object-contain"
          fallback={<div className="w-full aspect-[4/3] bg-white/10"/>}/>
      </StoredPhotoLightbox>
    </div>
  );
};

export default PhotoModal;