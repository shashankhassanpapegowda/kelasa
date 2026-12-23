import { useI18n } from "@/lib/i18n";
import { proxyBadgeText } from "@/lib/proxyAttendance.mjs";

export default function ProxyBadge({ record, testid }) {
  const { t } = useI18n();
  const text = proxyBadgeText(record, t);
  if (!text) return null;
  return (
    <span
      className="inline-block max-w-full text-[10px] leading-snug px-1.5 py-0.5 bg-[#E0E7FF] text-[#3730A3] break-words"
      data-testid={testid || `proxy-badge-${record.record_id || "row"}`}
    >
      {text}
    </span>
  );
}
