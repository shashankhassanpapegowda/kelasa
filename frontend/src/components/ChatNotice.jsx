import { useI18n } from "@/lib/i18n";

export const CHAT_STAFF_NOTICE = "Messages are visible to the admin. Messages and photos are deleted after 7 days.";

export default function ChatNotice({ className = "" }) {
  const { t } = useI18n();
  return (
    <p className={`text-[11px] text-muted-foreground ${className}`} data-testid="chat-staff-notice">
      {t("wish.notice")}
    </p>
  );
}
