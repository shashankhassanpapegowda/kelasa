# Deploy

## Frontend build

From `frontend/`, `yarn build` compiles the CRA/Craco app and then runs `node scripts/check-build.js` (`postbuild` in `package.json`). The check fails the build if any file under `build/static/js` contains `undefined/api`.

That string is baked in when `REACT_APP_BACKEND_URL` is unset and the API base URL is interpolated without a fallback. `frontend/src/lib/api.js` defaults the variable to `""`, so an unset build uses same-origin `/api`. Set `REACT_APP_BACKEND_URL` (no trailing slash) only when the API is on another origin.

Do not deploy a `build/` that failed this check.
