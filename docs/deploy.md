# Deploy

## Frontend build

From `frontend/`, `yarn build` compiles the CRA/Craco app and then runs `node scripts/check-build.js` (`postbuild` in `package.json`). The check fails the build if any file under `build/static/js` contains `undefined/api`.

That string is baked in when `REACT_APP_BACKEND_URL` is unset and the API base URL is interpolated without a fallback. `frontend/src/lib/api.js` defaults the variable to `""`, so an unset build uses same-origin `/api`. Set `REACT_APP_BACKEND_URL` (no trailing slash) only when the API is on another origin.

Do not deploy a `build/` that failed this check.

## nginx

Production TLS, the SPA, and `/api` reverse-proxy live in `deploy/nginx/kelasa.conf`. That file turns `server_tokens` off and sets HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` (geolocation and camera allowed for this origin), and a Content-Security-Policy that still allows the React app, the service worker, OpenStreetMap/Carto tiles, Google Fonts, Leaflet CSS, and webcam/selfie capture.

Point nginx at the built `frontend/build` directory and proxy `/api/` to the FastAPI process. After installing a new config, reload nginx.
