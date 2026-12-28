import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { storedPhotoHidden } from "@/lib/photoAccess.mjs";
import { canExpandStoredPhoto } from "@/lib/photoExpand.mjs";
import StoredPhotoLightbox from "@/components/StoredPhotoLightbox";

const cache = new Map();

const loadBlobUrl = (path) => {
  if (!cache.has(path)) {
    const p = api.get(`/files/${path}`, { responseType: "blob" })
      .then(res => URL.createObjectURL(res.data))
      .catch(err => { cache.delete(path); throw err; });
    cache.set(path, p);
  }
  return cache.get(path);
};

/** Auth-aware <img> for object-storage files; blob URLs are cached per path.
 * Super admins can click a profile or punch photo to open it full size.
 */
export default function AuthPhoto({ path, className, alt = "", fallback = null, title, caption, expandable, testId }) {
  const { t } = useI18n();
  const auth = useAuth();
  const hidden = storedPhotoHidden(auth?.user?.role, path);
  const expand = canExpandStoredPhoto(auth?.user?.role, path, expandable);
  const [src, setSrc] = useState(null);
  const [err, setErr] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    setSrc(null); setErr(false);
    if (!path || hidden) return;
    let cancelled = false;
    loadBlobUrl(path).then(u => { if (!cancelled) setSrc(u); }).catch(() => { if (!cancelled) setErr(true); });
    return () => { cancelled = true; };
  }, [path, hidden]);

  if (hidden || !path || err) return fallback;
  if (!src) return <div className={`${className} bg-secondary animate-pulse`}/>;
  const image = <img src={src} alt={alt || title || ""} className={className}/>;
  if (!expand) return image;
  return (
    <>
      <button
        type="button"
        onClick={(event) => { event.stopPropagation(); setOpen(true); }}
        className="block max-w-full border-0 bg-transparent p-0 cursor-zoom-in"
        data-testid={testId || "stored-photo-open"}
        aria-label={title || alt || t("photo.view")}
      >
        {image}
      </button>
      {open && (
        <StoredPhotoLightbox title={title} caption={caption} alt={alt} onClose={() => setOpen(false)}>
          <img src={src} alt={alt || title || t("photo.view")} className="w-full max-h-[85dvh] object-contain"/>
        </StoredPhotoLightbox>
      )}
    </>
  );
}
