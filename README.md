# CivicResolve

CivicResolve is a React/Vite frontend with a FastAPI backend. The original single-file prototype is preserved in `CivicResolve.html`.

## Deploy to Render

This repository includes a Render Blueprint (`render.yaml`) that creates:

- A static site for the Vite app.
- A FastAPI web service for authentication and AI endpoints.
- A persistent disk for the SQLite database.

### Steps

1. Push this repository to GitHub.
2. In Render, choose **New → Blueprint**, connect the repository, and apply the `render.yaml` blueprint.
3. Wait for both services to finish deploying. Open the URL for `civicresolve-frontend` and copy its origin (scheme and host only, for example `https://your-site.onrender.com`).
4. In the `civicresolve-api` service's environment settings, set `CORS_ORIGINS` to that exact frontend origin and redeploy the API. The backend health endpoint is `/api/health`.
5. Optionally set `GEMINI_API_KEY` on the API service for Gemini-powered responses; it can be left unset to use the local AI engine.

Render generates the JWT `SECRET_KEY`, sets the frontend's API host, and stores SQLite data on a persistent disk. The backend's Starter instance and persistent disk are paid Render resources; the frontend static site can use Render's free static-site plan. Check Render's current pricing before applying the Blueprint. If you add a custom frontend domain, add its HTTPS origin to the comma-separated `CORS_ORIGINS` setting on the API service.

### Demo accounts and data

Citizen registration works without preloaded users. To enable the preconfigured demo logins, open the API service's Shell in Render and run `cd backend && python -m app.seed`. This seeds fixed demo credentials, so only do this for a demo deployment where those accounts are safe to expose. Incident and notification data is still mock, in-memory frontend data; it is not shared between users or persisted to the backend database.

### Local development

From the repository root:

```sh
npm run dev
```

Run the API separately when needed:

```sh
npm run backend
```

The Vite development server proxies `/api` requests to `http://127.0.0.1:8000`. In production, `VITE_API_BASE_URL` supplies the full API base URL instead.

### Google Maps

For local development, set `VITE_GOOGLE_MAPS_API_KEY` in the repository-root `.env` file and restart Vite. The root `.env` is ignored by Git. For Render, enter the key as the `VITE_GOOGLE_MAPS_API_KEY` environment variable for `civicresolve-frontend`; Vite needs it at build time.

Vite embeds `VITE_` variables in the frontend bundle, so this key is visible to browser users and is not a server-side secret. Use a demo key restricted to the deployed site referrers and the Maps JavaScript API, and configure appropriate quotas in Google Cloud. Google may require billing to be enabled for Maps usage; configure that yourself. The app does not create keys or enable billing.

Incidents without valid latitude/longitude are not placed on the map. The current incident list is in-memory mock data and does not contain geographic coordinates, and there is no backend incident table/API yet. To map future reports accurately, collect a location pin or geocoded coordinates from the reporter and persist latitude/longitude with each incident in the incident API/database. Do not infer coordinates from the incident's address text without geocoding it.
