import { CheckCircle } from "@phosphor-icons/react";
import AuthPhoto from "@/components/AuthPhoto";
import { useI18n } from "@/lib/i18n";
import { faceProof, livenessPassed } from "@/lib/punchPhoto.mjs";

/** Small green badge for a punch whose face check was clean and whose JPEG was not stored. */
export function FaceVerifiedBadge({ matchPercent, liveness, tone = "light", className = "" }) {
  const { t } = useI18n();
  const live = livenessPassed(liveness);
  const dark = tone === "dark";
  return (
    <span
      data-testid="face-verified-badge"
      className={`inline-flex flex-wrap items-center gap-1 text-[11px] font-medium px-1.5 py-0.5 ${
        dark ? "bg-white/15 text-white" : "bg-[#E7F7EE] text-[#15803D]"
      } ${className}`}
    >
      <CheckCircle size={12} weight="fill"/>
      <span>{t("face.verified")}</span>
      {matchPercent != null && <span className="font-mono">{t("face.match", { pct: matchPercent })}</span>}
      {live && <span className="font-mono">{t("face.live")}</span>}
    </span>
  );
}

/** Thumbnail when a photo was stored, otherwise the Face verified badge. */
export function PunchProof({ record, prefix, onOpen, className, testId }) {
  const proof = faceProof(record, prefix);
  if (proof.path) {
    const photo = (
      <AuthPhoto path={proof.path} title={record?.name} caption={prefix} expandable={!onOpen} className={className} fallback={<div className={`${className} bg-secondary`}/>}/>
    );
    if (!onOpen) return photo;
    return (
      <button type="button" onClick={() => onOpen(proof.path)} className="border border-border hover:border-primary" data-testid={testId}>
        {photo}
      </button>
    );
  }
  if (proof.verified) return <FaceVerifiedBadge matchPercent={proof.matchPercent} liveness={proof.liveness}/>;
  return null;
}

export { faceProof };
