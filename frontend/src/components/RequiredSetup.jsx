import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Check, SignOut } from "@phosphor-icons/react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import LanguageToggle from "@/components/LanguageToggle";
import SelfieCapture from "@/components/SelfieCapture";
import {
  enablePush,
  isIOS,
  isStandalone,
  pushSupported,
  syncPushSubscription,
} from "@/lib/push";
import {
  adminBypassesSetup,
  faceEnrollmentRequired,
  pushStepMode,
  setupBlocksAccess,
} from "@/lib/requiredSetup.mjs";

const pushCache = { userId: null, state: null };

async function probePush() {
  const ios = isIOS();
  const standalone = isStandalone();
  const supported = pushSupported();
  const permission = typeof Notification === "undefined" ? "unsupported" : Notification.permission;
  let pushConfigured = null;
  if (!supported) pushConfigured = false;
  else if (!(ios && !standalone)) {
    try {
      const { data } = await api.get("/push/public-key");
      pushConfigured = Boolean(data?.public_key);
    } catch {
      pushConfigured = null;
    }
  }
  let subscribed = false;
  if (permission === "granted" && supported && !(ios && !standalone)) {
    const sub = await syncPushSubscription();
    if (sub) {
      try {
        const { data } = await api.get("/push/status", { params: { endpoint: sub.endpoint } });
        subscribed = Boolean(data?.this_device);
      } catch {
        subscribed = false;
      }
    }
  }
  return { ios, standalone, pushSupported: supported, pushConfigured, permission, subscribed };
}

function Loading() {
  const { t } = useI18n();
  return (
    <div className="min-h-screen grid place-items-center p-8">
      <div className="w-72">
        <div className="label-overline mb-3">{t("setup.checking")}</div>
        <div className="loading-bar"/>
      </div>
    </div>
  );
}

function StepBadge({ n, done }) {
  return (
    <span className={`w-7 h-7 shrink-0 grid place-items-center text-sm font-mono ${done ? "bg-ok text-white" : "bg-foreground text-background"}`}>
      {done ? <Check size={14} weight="bold"/> : n}
    </span>
  );
}

function RequiredSetupScreen({ user, setUser, push, setPush, showConsoleLink, onSignOut }) {
  const { t } = useI18n();
  const [faceOpen, setFaceOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const faceRequired = faceEnrollmentRequired({ role: user?.role });
  const faceDone = user?.face_enrolled === true;
  const mode = pushStepMode(push);
  const pushDone = mode === "ready";

  const enroll = async ({ image_b64 }) => {
    try {
      const { data } = await api.post("/profile/me/face-enroll", { image_b64 });
      setUser({
        ...user,
        face_enrolled: true,
        face_needs_reenroll: false,
        face_photo_path: data.face_photo_path,
      });
      setFaceOpen(false);
      toast.success(t("face.enrollDone"));
    } catch (err) {
      toast.error(err?.response?.data?.detail || t("face.enrollFail"));
      throw err;
    }
  };

  const turnOn = async () => {
    setBusy(true);
    try {
      const permission = await Notification.requestPermission();
      setPush((prev) => ({ ...prev, permission }));
      if (permission !== "granted") return;
      const sub = await enablePush();
      if (!sub) throw new Error(t("setup.pushFail"));
      const { data } = await api.get("/push/status", { params: { endpoint: sub.endpoint } });
      if (!data?.this_device) throw new Error(t("setup.pushNotRegistered"));
      setPush((prev) => ({ ...prev, permission: "granted", subscribed: true }));
      toast.success(t("setup.pushDone"));
    } catch (err) {
      const permission = typeof Notification === "undefined" ? "unsupported" : Notification.permission;
      const pushBroken = /push/i.test(String(err?.message || "")) || err?.name === "AbortError" || err?.name === "NotSupportedError";
      setPush((prev) => ({ ...prev, permission, pushSupported: pushBroken ? false : prev.pushSupported }));
      if (permission !== "denied") {
        toast.error(err?.response?.data?.detail || err?.message || t("setup.pushFail"));
      }
    } finally {
      setBusy(false);
    }
  };

  const checkAgain = async () => {
    setBusy(true);
    try {
      setPush(await probePush());
    } catch {
      toast.error(t("setup.pushFail"));
    } finally {
      setBusy(false);
    }
  };

  const action = "mt-3 bg-foreground text-background px-4 py-2.5 text-sm hover:bg-primary transition-colors disabled:opacity-50";

  return (
    <div className="min-h-screen bg-background flex flex-col" data-testid="required-setup">
      <header className="bg-card border-b border-border" style={{ paddingTop: "env(safe-area-inset-top)" }}>
        <div className="px-4 sm:px-6 min-h-16 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <img src="/icons/logo-black.png" alt="" className="w-10 h-10 object-contain shrink-0"/>
            <div className="leading-tight min-w-0">
              <div className="text-base leading-none" style={{ fontFamily: "'Hubballi', sans-serif" }}>ಕೆಲಸ</div>
              <div className="text-xs text-muted-foreground">Kelasa</div>
            </div>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <LanguageToggle/>
            <button
              type="button"
              onClick={onSignOut}
              data-testid="setup-sign-out"
              aria-label={t("nav.signOut")}
              className="icon-btn"
            >
              <SignOut size={16} weight="bold"/>
              <span className="hidden sm:inline">{t("nav.signOut")}</span>
            </button>
          </div>
        </div>
      </header>
      <main className="flex-1 px-4 sm:px-6 py-8" style={{ paddingBottom: "calc(2rem + env(safe-area-inset-bottom))" }}>
        <div className="max-w-lg mx-auto">
          <div className="label-overline">{t("setup.kicker")}</div>
          <h1 className="page-title">{faceRequired ? t("setup.title") : t("setup.titlePush")}</h1>
          <p className="mt-2 text-sm text-muted-foreground">{faceRequired ? t("setup.body") : t("setup.bodyPush")}</p>
          <ol className="mt-6 space-y-4">
            {faceRequired && (
              <li className="border border-border bg-card p-4" data-testid="setup-step-face">
                <div className="flex items-start gap-3">
                  <StepBadge n="1" done={faceDone}/>
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">{t("setup.faceTitle")}</div>
                    <p className="text-sm text-muted-foreground mt-1">{faceDone ? t("setup.faceDone") : t("setup.faceBody")}</p>
                    {!faceDone && (
                      <button type="button" onClick={() => setFaceOpen(true)} className={action} data-testid="setup-enroll-face">
                        {t("setup.faceAction")}
                      </button>
                    )}
                  </div>
                </div>
              </li>
            )}
            <li className="border border-border bg-card p-4" data-testid="setup-step-push">
              <div className="flex items-start gap-3">
                <StepBadge n={faceRequired ? "2" : "1"} done={pushDone}/>
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{t("setup.pushTitle")}</div>
                  {pushDone ? (
                    <p className="text-sm text-muted-foreground mt-1">{t("setup.pushDone")}</p>
                  ) : mode === "ios" ? (
                    <div data-testid="setup-ios-help">
                      <p className="text-sm font-medium mt-1">{t("setup.iosTitle")}</p>
                      <ol className="mt-2 text-sm text-muted-foreground list-decimal pl-4 space-y-1">
                        <li>{t("setup.ios1")}</li>
                        <li>{t("setup.ios2")}</li>
                        <li>{t("setup.ios3")}</li>
                        <li>{t("setup.ios4")}</li>
                      </ol>
                    </div>
                  ) : mode === "denied" ? (
                    <div data-testid="setup-denied-help">
                      <p className="text-sm font-medium mt-1">{t("setup.deniedTitle")}</p>
                      <ol className="mt-2 text-sm text-muted-foreground list-decimal pl-4 space-y-1">
                        <li>{t("setup.denied1")}</li>
                        <li>{t("setup.denied2")}</li>
                        <li>{t("setup.denied3")}</li>
                        <li>{t("setup.denied4")}</li>
                      </ol>
                    </div>
                  ) : mode === "unsupported" ? (
                    <p className="text-sm text-muted-foreground mt-1" data-testid="setup-unsupported">{t("setup.unsupported")}</p>
                  ) : (
                    <p className="text-sm text-muted-foreground mt-1">{t("setup.pushBody")}</p>
                  )}
                  {!pushDone && mode === "prompt" && (
                    <button type="button" onClick={turnOn} disabled={busy} className={action} data-testid="setup-enable-push">
                      {t("setup.pushAction")}
                    </button>
                  )}
                  {!pushDone && mode !== "prompt" && (
                    <button type="button" onClick={checkAgain} disabled={busy} className={action} data-testid="setup-check-again">
                      {t("setup.checkAgain")}
                    </button>
                  )}
                </div>
              </div>
            </li>
          </ol>
          {showConsoleLink && (
            <Link to="/admin" className="mt-6 inline-flex text-sm underline" data-testid="setup-back-console">
              {t("setup.backToConsole")}
            </Link>
          )}
        </div>
      </main>
      {faceRequired && (
        <SelfieCapture
          open={faceOpen}
          title={t("face.enrollTitle")}
          subtitle={t("face.enrollHelp")}
          cta={t("face.enroll")}
          onClose={() => setFaceOpen(false)}
          onCapture={enroll}
        />
      )}
    </div>
  );
}

export default function SetupGate({ children }) {
  const { user, setUser, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const probeGen = useRef(0);
  const cached = pushCache.userId === user?.user_id ? pushCache.state : null;
  const [push, setPush] = useState(cached);

  const remember = (next) => {
    probeGen.current += 1;
    setPush((prev) => {
      const state = typeof next === "function" ? next(prev) : next;
      pushCache.userId = user?.user_id || null;
      pushCache.state = state;
      return state;
    });
  };

  useEffect(() => {
    const mine = ++probeGen.current;
    let cancel = false;
    probePush()
      .then((next) => {
        if (cancel || mine !== probeGen.current) return;
        pushCache.userId = user?.user_id || null;
        pushCache.state = next;
        setPush(next);
      })
      .catch(() => {
        if (cancel || mine !== probeGen.current) return;
        setPush((prev) => prev || {
          ios: isIOS(),
          standalone: isStandalone(),
          pushSupported: pushSupported(),
          pushConfigured: null,
          permission: typeof Notification === "undefined" ? "unsupported" : Notification.permission,
          subscribed: false,
        });
      });
    return () => { cancel = true; };
  }, [user?.user_id]);

  if (!push) return <Loading/>;

  const input = {
    role: user?.role,
    path: location.pathname,
    faceEnrolled: user?.face_enrolled === true,
    ...push,
  };
  if (!setupBlocksAccess(input)) return children;

  return (
    <RequiredSetupScreen
      user={user}
      setUser={setUser}
      push={push}
      setPush={remember}
      showConsoleLink={adminBypassesSetup({ ...input, path: "/admin" })}
      onSignOut={async () => {
        pushCache.userId = null;
        pushCache.state = null;
        await logout();
        navigate("/", { replace: true });
      }}
    />
  );
}
