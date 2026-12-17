import { useI18n } from "@/lib/i18n";

export default function LanguageToggle({ className = "" }) {
  const { lang, setLang, t } = useI18n();
  const btn = "min-h-9 whitespace-nowrap px-2.5 py-1 text-[11px] leading-tight focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:z-10";
  return (
    <div className={`inline-flex border border-border shrink-0 ${className}`} role="group" aria-label={t("lang.group")} data-testid="lang-toggle">
      <button type="button" onClick={() => setLang("en")} aria-pressed={lang === "en"} data-testid="lang-en"
        className={`${btn} ${lang === "en" ? "bg-foreground text-background" : "hover:bg-secondary"}`}>
        EN
      </button>
      <button type="button" onClick={() => setLang("kn")} aria-pressed={lang === "kn"} data-testid="lang-kn"
        className={`${btn} ${lang === "kn" ? "bg-foreground text-background" : "hover:bg-secondary"}`}>
        ಕನ್ನಡ
      </button>
    </div>
  );
}
