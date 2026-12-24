import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import { unreadPinned } from "@/lib/employeeHub.mjs";
import { Megaphone, PushPin } from "@phosphor-icons/react";

export default function UnreadNoticesBanner({ notices = [], onRead }) {
  const { t } = useI18n();
  const unread = unreadPinned(notices);
  const shown = unread.slice(0, 2);
  const extra = unread.length - shown.length;
  const [acking, setAcking] = useState(null);
  if (!unread.length) return null;

  const mark = async (notice) => {
    const id = notice.notice_id || notice.announcement_id;
    setAcking(id);
    try {
      await api.post(`/notices/${id}/read`);
      toast.success(t("notice.acked"));
      onRead?.(id);
    } catch {
      toast.error(t("notice.ackFail"));
    } finally {
      setAcking(null);
    }
  };

  return (
    <section className="mt-6 space-y-3" data-testid="unread-notices-banner">
      {shown.map((notice) => {
        const id = notice.notice_id || notice.announcement_id;
        return (
          <div key={id} className="border border-border bg-card p-4 flex items-start gap-3" data-testid={`unread-notice-${id}`}>
            {notice.pinned ? <PushPin size={16} weight="fill" className="text-primary mt-0.5 shrink-0"/> : <Megaphone size={16} weight="bold" className="text-primary mt-0.5 shrink-0"/>}
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <div className="text-sm font-medium">{notice.title}</div>
                <span className="bg-danger text-white text-xs font-mono px-1.5 py-0.5">{t("notice.unread")}</span>
              </div>
              {notice.body && <p className="text-sm text-muted-foreground mt-0.5 line-clamp-2">{notice.body}</p>}
              <div className="mt-2 flex items-center gap-3 flex-wrap">
                <button type="button" disabled={acking === id} onClick={() => mark(notice)}
                  className="bg-foreground text-background px-3 py-1.5 text-xs font-medium disabled:opacity-50"
                  data-testid={`notice-read-${id}`}>
                  {acking === id ? t("notice.acking") : t("notice.ack")}
                </button>
                <Link to="/leave" className="text-xs underline">{t("dash.seeAll")}</Link>
              </div>
            </div>
          </div>
        );
      })}
      {extra > 0 && (
        <div className="text-xs text-muted-foreground" data-testid="unread-notices-more">
          {t("notice.unreadCount", { count: extra })}
        </div>
      )}
    </section>
  );
}
