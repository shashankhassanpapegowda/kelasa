export const CHAT_STAFF_NOTICE = "Messages are visible to the admin. Messages and photos are deleted after 7 days.";

export default function ChatNotice({ className = "" }) {
  return (
    <p className={`text-[11px] text-muted-foreground ${className}`} data-testid="chat-staff-notice">
      {CHAT_STAFF_NOTICE}
    </p>
  );
}
