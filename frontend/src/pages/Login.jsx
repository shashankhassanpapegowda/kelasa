import { useState } from "react";
import { api, setToken, apiErrorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { ArrowRight, MapTrifold, ClockClockwise, ShieldCheck, Eye, EyeSlash, WarningCircle, CaretLeft } from "@phosphor-icons/react";
import LanguageToggle from "@/components/LanguageToggle";
import { useI18n } from "@/lib/i18n";

const inputClass =
  "w-full min-h-12 border border-border bg-background px-3 text-base text-foreground placeholder:text-muted-foreground outline-none transition-colors focus:border-primary focus-visible:ring-2 focus-visible:ring-primary/40 disabled:cursor-wait";

const focusRing =
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground";

export default function Login() {
  const { setUser } = useAuth();
  const { t } = useI18n();
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const res = await api.post("/auth/login", { email: email.trim(), password });
      if (res.data.session_token) setToken(res.data.session_token);
      setUser(res.data.user);
    } catch (err) {
      setError(apiErrorMessage(err, t("login.signError")));
    } finally {
      setBusy(false);
    }
  };

  const sendReset = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await api.post("/auth/forgot-password", { email: email.trim() });
      setSent(true);
      toast.success(t("login.resetToast"));
    } catch (err) {
      setError(apiErrorMessage(err, t("login.resetError")));
    } finally {
      setBusy(false);
    }
  };

  const errorId = mode === "login" ? "login-error" : "forgot-error";

  return (
    <div
      className="kelasa-login flex min-h-screen flex-col bg-background text-foreground"
      style={{ minHeight: "calc(100dvh - env(safe-area-inset-top) - env(safe-area-inset-bottom))" }}
    >
      <div className="h-1 shrink-0 bg-primary" aria-hidden="true" />

      <div className="flex flex-1 flex-col lg:px-8 lg:py-10">
        <header className="flex items-start justify-between gap-3 px-5 pb-2 pt-5 lg:hidden" data-testid="login-brand">
          <div className="flex min-w-0 items-center gap-3">
            <Crest className="h-16 w-16 shrink-0 border border-border" />
            <div className="min-w-0 leading-tight">
              <div className="text-[1.7rem] leading-none" style={{ fontFamily: "'Hubballi', sans-serif" }}>ಕೆಲಸ</div>
              <div className="mt-1 text-xs font-semibold tracking-[0.16em] text-foreground/80">KELASA</div>
              <div className="mt-1 text-[11px] leading-snug text-muted-foreground">Gyarahalli Thammayya Groups</div>
            </div>
          </div>
        </header>

        <p className="px-5 pb-4 text-xs font-medium text-muted-foreground lg:hidden" data-testid="login-campuses">
          <span className="mr-2 uppercase tracking-[0.14em]">{t("login.campusLabel")}</span>
          <span className="text-foreground">{t("login.campuses")}</span>
        </p>

        <div className="flex w-full flex-1 flex-col lg:my-auto lg:mx-auto lg:max-w-5xl lg:min-h-[36rem] lg:flex-none lg:grid lg:grid-cols-[minmax(0,0.94fr)_minmax(0,1.06fr)] lg:border lg:border-border lg:bg-card">
          <aside className="hidden flex-col justify-between bg-foreground p-10 text-white lg:flex xl:p-12">
            <div>
              <Crest className="h-28 w-28" />
              <div className="mt-6 text-5xl leading-none text-white" style={{ fontFamily: "'Hubballi', sans-serif" }}>ಕೆಲಸ</div>
              <div className="mt-3 text-sm font-semibold tracking-[0.18em] text-white/80">KELASA</div>
              <p className="mt-2 text-sm text-white/85">Gyarahalli Thammayya Groups</p>
              <p className="mt-1 text-sm text-white/75" data-testid="login-motto">{t("login.motto")}</p>
              <h2 className="mt-8 max-w-sm text-2xl font-semibold leading-snug tracking-tight text-white">
                {t("login.hero")}
              </h2>
              <p className="mt-3 max-w-sm text-sm leading-relaxed text-white/75">
                {t("login.heroBody")}
              </p>
            </div>
            <div className="mt-10">
              <div className="grid grid-cols-3 gap-4 border-t border-white/15 pt-6">
                <Feature tone="dark" icon={<ClockClockwise size={18} weight="bold" />} label={t("login.attendance")} />
                <Feature tone="dark" icon={<MapTrifold size={18} weight="bold" />} label={t("login.field")} />
                <Feature tone="dark" icon={<ShieldCheck size={18} weight="bold" />} label={t("login.roles")} />
              </div>
              <p className="mt-6 text-xs font-medium tracking-wide text-white/80" data-testid="login-campuses-desktop">
                {t("login.campusLabel")} · {t("login.campuses")}
              </p>
              <div className="mt-3 flex items-center gap-2.5 text-white/70">
                <img src="/icons/icon-512.png" alt="" className="h-6 w-6 bg-white object-contain" />
                <span className="text-[11px] tracking-wide">{t("login.powered")}</span>
              </div>
            </div>
          </aside>

          <section className="flex flex-1 flex-col border-y border-border bg-card px-5 py-6 sm:px-8 lg:justify-center lg:border-0 lg:px-10 lg:py-12">
            <div className="mb-4 flex flex-col gap-3 lg:mb-6 lg:flex-row lg:items-center lg:justify-between">
              <LanguageToggle className="self-end lg:order-2 lg:self-auto" />
              <div className="label-overline lg:order-1" data-testid="login-overline">{t("login.overline")}</div>
            </div>

            <h1 className="max-w-md text-3xl font-semibold leading-[1.15] tracking-tight lg:text-4xl">
              {mode === "login" ? t("login.title") : t("login.resetTitle")}
            </h1>

            {mode === "login" ? (
              <form onSubmit={submit} className="mt-6 max-w-md space-y-4" data-testid="login-form" aria-busy={busy}>
                <div>
                  <label htmlFor="kelasa-login-email" className="mb-1.5 block text-sm font-medium">{t("login.email")}</label>
                  <input
                    id="kelasa-login-email"
                    type="email"
                    name="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    data-testid="login-email"
                    autoComplete="username"
                    inputMode="email"
                    autoCapitalize="none"
                    autoCorrect="off"
                    spellCheck={false}
                    placeholder="you@company.com"
                    disabled={busy}
                    aria-invalid={error ? true : undefined}
                    aria-describedby={error ? errorId : undefined}
                    className={inputClass}
                  />
                </div>
                <div>
                  <label htmlFor="kelasa-login-password" className="mb-1.5 block text-sm font-medium">{t("login.password")}</label>
                  <div className="relative">
                    <input
                      id="kelasa-login-password"
                      type={showPassword ? "text" : "password"}
                      name="password"
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      data-testid="login-password"
                      autoComplete="current-password"
                      placeholder="••••••••"
                      disabled={busy}
                      aria-invalid={error ? true : undefined}
                      aria-describedby={error ? errorId : undefined}
                      className={`${inputClass} pr-14`}
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((open) => !open)}
                      aria-pressed={showPassword}
                      aria-label={showPassword ? t("login.hidePassword") : t("login.showPassword")}
                      data-testid="login-password-toggle"
                      disabled={busy}
                      className={`absolute right-1 top-1/2 grid min-h-11 min-w-11 -translate-y-1/2 place-items-center text-muted-foreground hover:text-foreground disabled:cursor-wait ${focusRing}`}
                    >
                      {showPassword ? <EyeSlash size={18} weight="bold" aria-hidden="true" /> : <Eye size={18} weight="bold" aria-hidden="true" />}
                    </button>
                  </div>
                </div>

                {error && (
                  <p id={errorId} role="alert" className="flex items-start gap-2 text-sm font-medium text-[#9B1C1C]" data-testid="login-error">
                    <WarningCircle size={16} weight="bold" className="mt-0.5 shrink-0" aria-hidden="true" />
                    <span>{error}</span>
                  </p>
                )}

                <button
                  type="submit"
                  disabled={busy}
                  data-testid="login-submit"
                  aria-busy={busy}
                  className={`group w-full overflow-hidden bg-primary text-primary-foreground hover:bg-[#0035C4] disabled:cursor-wait transition-colors ${focusRing}`}
                >
                  <span className={`block h-[3px] w-full ${busy ? "loading-bar" : ""}`} aria-hidden="true" />
                  <span className="flex min-h-12 items-center justify-between gap-3 px-5">
                    <span className="font-medium tracking-tight">{busy ? t("login.signingIn") : t("login.submit")}</span>
                    <ArrowRight size={18} weight="bold" className="transition-transform group-hover:translate-x-1 motion-reduce:transform-none" aria-hidden="true" />
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => { setMode("forgot"); setError(""); setSent(false); }}
                  data-testid="forgot-password-link"
                  className={`inline-flex min-h-11 items-center text-sm font-medium text-primary underline decoration-primary/40 underline-offset-4 hover:decoration-primary ${focusRing}`}
                >
                  {t("login.forgot")}
                </button>
              </form>
            ) : (
              <div className="mt-6 max-w-md space-y-4" data-testid="forgot-form">
                {sent ? (
                  <div className="border border-border bg-background p-5" data-testid="reset-sent" role="status">
                    <p className="text-sm">{t("login.sent")}</p>
                    <p className="mt-2 text-sm text-muted-foreground">{t("login.spam")}</p>
                  </div>
                ) : (
                  <form onSubmit={sendReset} className="space-y-4" aria-busy={busy}>
                    <p className="text-sm leading-relaxed text-muted-foreground">{t("login.forgotHelp")}</p>
                    <div>
                      <label htmlFor="kelasa-forgot-email" className="mb-1.5 block text-sm font-medium">{t("login.email")}</label>
                      <input
                        id="kelasa-forgot-email"
                        type="email"
                        name="email"
                        required
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        data-testid="forgot-email"
                        autoComplete="email"
                        inputMode="email"
                        autoCapitalize="none"
                        autoCorrect="off"
                        spellCheck={false}
                        placeholder="you@company.com"
                        disabled={busy}
                        aria-invalid={error ? true : undefined}
                        aria-describedby={error ? errorId : undefined}
                        className={inputClass}
                      />
                    </div>
                    {error && (
                      <p id={errorId} role="alert" className="flex items-start gap-2 text-sm font-medium text-[#9B1C1C]" data-testid="forgot-error">
                        <WarningCircle size={16} weight="bold" className="mt-0.5 shrink-0" aria-hidden="true" />
                        <span>{error}</span>
                      </p>
                    )}
                    <button
                      type="submit"
                      disabled={busy}
                      data-testid="send-reset-btn"
                      aria-busy={busy}
                      className={`w-full overflow-hidden bg-primary text-primary-foreground hover:bg-[#0035C4] disabled:cursor-wait transition-colors ${focusRing}`}
                    >
                      <span className={`block h-[3px] w-full ${busy ? "loading-bar" : ""}`} aria-hidden="true" />
                      <span className="flex min-h-12 items-center justify-center px-5 font-medium">
                        {busy ? t("login.sending") : t("login.sendReset")}
                      </span>
                    </button>
                  </form>
                )}
                <button
                  type="button"
                  onClick={() => { setMode("login"); setError(""); }}
                  data-testid="back-to-login"
                  className={`inline-flex min-h-11 items-center gap-1 text-sm font-medium text-foreground hover:text-primary ${focusRing}`}
                >
                  <CaretLeft size={14} weight="bold" aria-hidden="true" /> {t("login.back")}
                </button>
              </div>
            )}

            <p className="mt-5 max-w-md text-sm leading-relaxed text-muted-foreground">
              {t("login.noAccount")}
            </p>
          </section>
        </div>

        <footer className="mt-auto px-5 py-6 lg:hidden">
          <div className="grid grid-cols-3 gap-3 border-t border-border pt-5">
            <Feature icon={<ClockClockwise size={18} weight="bold" />} label={t("login.attendance")} />
            <Feature icon={<MapTrifold size={18} weight="bold" />} label={t("login.field")} />
            <Feature icon={<ShieldCheck size={18} weight="bold" />} label={t("login.roles")} />
          </div>
          <div className="mt-5 flex items-center gap-2.5 text-muted-foreground" data-testid="powered-by">
            <img src="/icons/icon-512.png" alt="" className="h-6 w-6 border border-border bg-white object-contain" />
            <span className="text-[11px] tracking-wide">{t("login.powered")}</span>
          </div>
        </footer>
      </div>
    </div>
  );
}

function Crest({ className = "" }) {
  return (
    <img
      src="/icons/icon-512.png"
      alt=""
      width={512}
      height={512}
      className={`bg-white object-contain ${className}`}
    />
  );
}

const Feature = ({ icon, label, tone = "light" }) => (
  <div className="flex min-w-0 flex-col gap-2">
    <div className={tone === "dark" ? "text-white" : "text-primary"} aria-hidden="true">{icon}</div>
    <div className={`text-[11px] font-semibold uppercase leading-snug tracking-[0.12em] ${tone === "dark" ? "text-white/80" : "text-muted-foreground"}`}>{label}</div>
  </div>
);
