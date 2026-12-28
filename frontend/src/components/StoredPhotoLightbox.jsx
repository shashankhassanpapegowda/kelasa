import { useEffect } from "react";
import { X } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";
import { lightboxCopy } from "@/lib/photoExpand.mjs";

/** Full-size view of one stored profile or punch photo. */
export default function StoredPhotoLightbox({ title, caption, alt, onClose, children }) {
  const { t } = useI18n();
  const copy = lightboxCopy({ title, caption, alt });

  useEffect(() => {
    const onKey = (event) => {
      if (event.key === "Escape") onClose?.();
    };
    window.addEventListener("keydown", onKey);
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = previous;
    };
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[1100] bg-black/80 flex items-center justify-center p-3 sm:p-6 pt-[max(0.75rem,env(safe-area-inset-top))] pb-[max(0.75rem,env(safe-area-inset-bottom))]"
      onClick={onClose}
      data-testid="stored-photo-lightbox"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={copy.title || t("photo.view")}
        onClick={(event) => event.stopPropagation()}
        className="w-full max-w-3xl max-h-[100dvh] bg-black text-white border border-white/15 flex flex-col"
      >
        <div className="flex items-start justify-between gap-3 px-4 py-3">
          <div className="min-w-0">
            {copy.title ? (
              <div className="text-base font-semibold break-words" data-testid="stored-photo-title">{copy.title}</div>
            ) : null}
            {copy.caption ? (
              <div className="text-sm text-white/75 break-words" data-testid="stored-photo-caption">{copy.caption}</div>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="shrink-0 min-h-11 min-w-11 grid place-items-center"
            data-testid="stored-photo-close"
            aria-label={t("photo.close")}
          >
            <X size={22} weight="bold"/>
          </button>
        </div>
        <div className="flex-1 grid place-items-center px-3 pb-4 max-h-[85dvh]">
          {children}
        </div>
      </div>
    </div>
  );
}
