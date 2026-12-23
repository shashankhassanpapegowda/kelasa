# Auth testing: email and password login

Sessions are server-side rows in `user_sessions` (not JWT). Password login issues an `HttpOnly`, `Secure`, `SameSite=Lax` `session_token` cookie. The browser uses that cookie (`withCredentials: true`) on same-origin `https://kelasa.gtgroups.in`. The API still accepts `Authorization: Bearer` for tests and non-browser clients. The frontend does not keep `gtg_session_token` in `localStorage`; any leftover value is cleared on load and logout.

Every authenticated route, including `/api/files/...` and CSV downloads, goes through the same session check: the session must exist, `expires_at` must still be in the future (401 if not), and `must_change_password` blocks everything except `/auth/me`, `/auth/change-password`, and `/auth/logout`.

Expired sessions are rejected immediately. MongoDB also drops them with a TTL index on `expires_at_dt` (a BSON date). Existing ISO-string `expires_at` values stay in place; startup copies them onto `expires_at_dt` so active sessions keep working.

## Endpoints
- `POST /api/auth/login` `{email, password}` → `{user, session_token}` + cookie
- `POST /api/auth/change-password` `{current_password, new_password}` (authenticated)
- `POST /api/auth/forgot-password` `{email}` → always `{ok:true}` (no account enumeration); emails a reset link. Limited to 5 requests per email and 10 per IP in 15 minutes (429 after that).
- `POST /api/auth/reset-password` `{token, new_password}` → clears all sessions for that user
- `PATCH /api/admin/employees/{user_id}/password` `{password}` (admin/sub-admin, scoped) → temporary password, forces change, ends their sessions
- `POST /api/auth/logout`

## Rules
- bcrypt hashes, never returned by any endpoint; minimum 8 characters
- 5 failed attempts per `{ip}:{email}` → 15 minute lockout (429), cleared on success
- Reset tokens: single-use, 1 hour TTL (`password_reset_tokens`, TTL index on `expires_at`)
- `must_change_password` forces the /change-password screen before anything else

## Email
Reset emails go out over SMTP (`SMTP_*` variables). The link base comes from `APP_PUBLIC_URL`.

## API checks
```
API=http://localhost:8000/api
curl -s -X POST $API/auth/login -H 'Content-Type: application/json' -d '{"email":"...","password":"..."}'
curl -s $API/auth/me -H "Authorization: Bearer <session_token>"
```
