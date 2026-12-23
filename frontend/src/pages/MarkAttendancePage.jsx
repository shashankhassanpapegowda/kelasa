import AppHeader from "@/components/AppHeader";
import MarkAttendanceTab from "@/components/admin/MarkAttendanceTab";
import { useI18n } from "@/lib/i18n";

export default function MarkAttendancePage() {
  const { t } = useI18n();
  return (
    <div className="min-h-screen bg-background flex flex-col">
      <AppHeader/>
      <main className="flex-1 px-4 sm:px-6 py-6 pb-[calc(2rem+env(safe-area-inset-bottom))]">
        <div className="label-overline">{t("nav.markAttendance")}</div>
        <h1 className="page-title">{t("proxy.title")}</h1>
        <div className="mt-6">
          <MarkAttendanceTab/>
        </div>
      </main>
    </div>
  );
}
