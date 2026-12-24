# Deploy

## Frontend build

From `frontend/`, `yarn build` compiles the CRA/Craco app and then runs `node scripts/check-build.js` (`postbuild` in `package.json`). The check fails the build if any file under `build/static/js` contains `undefined/api`.

That string is baked in when `REACT_APP_BACKEND_URL` is unset and the API base URL is interpolated without a fallback. `frontend/src/lib/api.js` defaults the variable to `""`, so an unset build uses same-origin `/api`. Set `REACT_APP_BACKEND_URL` (no trailing slash) only when the API is on another origin.

Do not deploy a `build/` that failed this check.

## nginx

Production TLS, the SPA, and `/api` reverse-proxy live in `deploy/nginx/kelasa.conf`. That file turns `server_tokens` off and sets HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` (geolocation, camera, and microphone allowed for this origin), and a Content-Security-Policy that still allows the React app, the service worker, OpenStreetMap/Carto tiles, Google Fonts, Leaflet CSS, webcam/selfie capture, and `wss:` on this origin for call signaling.

`/api/calls/ws` is proxied with WebSocket upgrade headers. After installing a new config, reload nginx. The browser sends a JSON ping about every 25 seconds and reconnects with backoff if the socket drops. An active call stays up for a short grace period (`CALL_DISCONNECT_GRACE_SECONDS`, default 20) so a mobile network blip does not hang up media that is still flowing peer-to-peer.

Optional TURN for calls: set `TURN_URLS` (comma-separated), `TURN_USERNAME`, and `TURN_CREDENTIAL` on the API process. Without them the app uses public STUN only. Never commit TURN secrets.
