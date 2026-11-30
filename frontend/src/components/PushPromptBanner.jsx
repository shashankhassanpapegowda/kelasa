import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BellSimpleRinging, DeviceMobile, X } from "@phosphor-icons/react";
import { useAuth } from "@/lib/auth";
import {
  currentSubscription, dismissPushPrompt, iosNeedsHomeScreen, pushPromptDismissed,
  pushSupported, syncPushSubscription,
} from "@/lib/push";

export default function PushPromptBanner() {
  const { user, loading } = useAuth();
  const [dismissed, setDismissed] = useState(() => pushPromptDismissed());
  const [mode, setMode] = useState(null);

  useEffect(() => {
    if (loading || !user || user.must_change_password || dismissed) {
      setMode(null);
      return undefined;
    }
    let cancel = false;
    (async () => {
      if (iosNeedsHomeScreen()) {
        if (!cancel) setMode("ios");
        return;
      }
      if (!pushSupported()) {
        if (!cancel) setMode(null);
        return;
      }
      if (Notification.permission === "granted") {
        await syncPushSubscription();
      }
      const sub = await currentSubscription();
      if (cancel) return;
      if (Notification.permission !== "default" && sub) {
        setMode(null);
        return;
      }
      setMode(Notification.permission === "denied" ? "denied" : "enable");
    })().catch(() => { if (!cancel) setMode(null); });
    return () => { cancel = true; };
  }, [user, loading, dismissed]);

  if (!mode) return null;

  const dismiss = () => {
    dismissPushPrompt();
    setDismissed(true);
    setMode(null);
  };

  const ios = mode === "ios";
  const copy = ios
    ? ["Add to Home Screen first", "iPhone only delivers Kelasa notifications from the installed app. Tap Share, choose Add to Home Screen, then open Kelasa from the icon."]
    : mode === "denied"
      ? ["Notifications are blocked", "Allow notifications for this site in your browser or phone settings, then turn them on from Profile."]
      : ["Turn on phone notifications", "Leave decisions, payslips and reminders can reach this phone even when Kelasa is closed."];

  return (
    <div className="border-b border-[#0047FF]/30 bg-[#0047FF]/5 px-4 sm:px-6 py-3" data-testid="push-prompt-banner">
      <div className="max-w-[1200px] mx-auto flex items-start justify-between gap-3">
        <div className="flex items-start gap-3 min-w-0">
          {ios ? <DeviceMobile size={18} weight="bold" className="text-primary mt-0.5 shrink-0"/> : <BellSimpleRinging size={18} weight="bold" className="text-primary mt-0.5 shrink-0"/>}
          <div className="min-w-0">
            <div className="text-sm font-medium">{copy[0]}</div>
            <div className="text-xs text-muted-foreground mt-0.5 max-w-2xl">{copy[1]}</div>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {!ios && (
            <Link to="/profile#phone-notifications" className="bg-foreground text-background px-3 py-1.5 text-sm hover:bg-primary transition-colors" data-testid="push-prompt-turn-on">
              {mode === "denied" ? "Open settings" : "Turn on"}
            </Link>
          )}
          <button onClick={dismiss} aria-label="Dismiss notification reminder" data-testid="push-prompt-dismiss"
            className="border border-border bg-card p-1.5 hover:bg-secondary">
            <X size={14} weight="bold"/>
          </button>
        </div>
      </div>
    </div>
  );
}
