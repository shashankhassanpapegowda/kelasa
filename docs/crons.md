# Scheduled jobs

All times Asia/Kolkata. Production runs them from a small cron container that calls `POST <backend>/api/cron/<job>` with `Authorization: Bearer $WEBHOOK_CRON_SECRET`.

- **morning-celebrations** — `0 8 * * *` → `/api/cron/celebrations`. 8am phone notification about today's birthdays and anniversaries the recipient can see (their own, plus their branch and any branches an admin has grouped with it; admins hear about everyone). At most one send per IST day (`cron_runs.key`). Celebrants get "Happy <occasions>, <first>!"; everyone else gets "Celebrations today: …". Devices with celebrations turned off are skipped.
- **checkout-reminders** — `*/15 * * * *` → `/api/cron/checkout-reminders`. Every 15 minutes, reminds on-duty staff on their phone once their shift has ended.
- **missed-checkout-digest** — `0 8 * * *` → `/api/cron/missed-checkout-digest`. 8am phone summary to admins and sub-admins of who missed check-out yesterday.
- **morning-digest** — `0 10 * * 1-6` → `/api/cron/morning-digest`. 10:00 AM IST, Monday to Saturday. A short phone summary for subscribed admins (every branch) and subscribed sub-admins (their own team): who has checked in, who is on approved leave, who is not in yet, late arrivals after the saved work-timing start (or the mapped shift start when no timing is set), and approvals still waiting — leave, attendance corrections, and, for admins, bank-detail changes. At most one send per IST day (`cron_runs.key` `morning-digest-YYYY-MM-DD`). A second call the same day does nothing.
- **selfie-purge** — `0 3 * * *` → `/api/cron/selfie-purge`. Clears check-in/out selfies older than the retention window (the current Asia/Kolkata month plus `SELFIE_RETENTION_MONTHS` previous months, default 1). Enrolment photos, avatars, and chat photos are kept.
- **chat-purge** — `30 3 * * *` → `/api/cron/chat-purge`. Daily at 03:30 IST. Deletes direct-chat messages and wish messages older than 7 days, and deletes their chat photos from disk. Newer messages in the same thread stay. A thread with nothing left is removed from the inbox. A second run does nothing when nothing is due. A missing photo file does not fail the job. Does not touch attendance selfies, enrolment photos, or avatars. The production crontab is wired when this is deployed, not by the app itself.

Operational notes
- Do not regenerate the VAPID keys: existing push subscriptions stop working.
- Keep the Bearer-token fallback for sessions (`Authorization: Bearer`, token in localStorage `gtg_session_token`); some Android browsers drop the cookie.
