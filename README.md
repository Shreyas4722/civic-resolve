# CivicResolve

CivicResolve is a React/Vite frontend with a FastAPI backend. The original single-file prototype is preserved in `CivicResolve.html`.

## AI architecture

The backend has four AI parts, all under `backend/app/ai/`.

| Part | File | What it does |
| --- | --- | --- |
| Vector database | `vector_store.py` | One Chroma database with two collections. `civic_kb` holds the knowledge base. `complaints` holds every citizen report. Stored on disk in `CHROMA_DIR`. |
| RAG chain | `rag_chain.py` | LangChain chain for the assistant: retrieve knowledge and similar complaints, build the prompt, call the model. |
| Incident pipeline | `pipeline.py` | LangChain chain run on every new report: classify, check duplicates, prioritize, route. |
| Classifier | `classifier.py` | Picks one of BBMP's 40 complaint categories and a priority from the report text. A linear SVM trained on the BBMP data pack, run with numpy (see "BBMP data" below). |
| Chat model | `llm.py` | NVIDIA Nemotron Ultra through an FCC proxy when `FCC_BASE_URL` is set, GPT when `OPENAI_API_KEY` is set, Gemini when `GEMINI_API_KEY` is set. With none set the assistant uses the local engine. |

**What happens to a report.** `POST /api/v1/incidents` runs the pipeline. The duplicate step searches the `complaints` collection for open incidents of the same category and scores each match from text similarity, distance and time. A report that scores above `DUP_THRESHOLD` is merged into the existing incident, which raises its report count and priority. Otherwise a new incident is opened. The report is saved in SQL and embedded into the vector database either way, and the original report is kept after a merge.

**Embeddings** use Chroma's bundled all-MiniLM-L6-v2 model on the CPU. No key is needed and no text leaves the server.

The weights and thresholds for duplicate detection and priority are settings in `backend/app/config.py` and can be overridden with environment variables. `SEASONAL_RAISE_FACTOR` (default 1.5) raises a report's severity one level when its category is in its peak month in BBMP's history, for example potholes in August or fallen trees in May.

## BBMP data

The app uses BBMP's 40 complaint categories and 11 departments, its 243 wards and 552 sample incidents (726 complaints, including 174 repeat reports). The files are in `backend/app/data/bbmp/`; its README lists sources and licences (the grievance data is ODbL; credit Vonter/bbmp-citizen-grievances).

| What | Where |
| --- | --- |
| Category and department list | `backend/app/taxonomy.py`, from `taxonomy.json`. The frontend keeps a copy at `CivicResolve/src/data/taxonomy.json`; a test fails if they differ |
| Wards | `wards` table. Each incident gets the ward whose centre is nearest its location (centres only, not boundaries) |
| Sample incidents | Loaded into an empty database on startup. `SEED_DATASET=demo` gives the original eight instead |
| Classifier accuracy | `classifier_metrics.json`: on 611 held-out texts, category 70.7%, department 79.9%, priority 72.7% (data pack baseline 67%, 69%, 71%) |
| Assistant knowledge | `bbmp_knowledge.md`, added to the `civic_kb` collection |

To move a database that already has the eight demo incidents to the BBMP data, stop the server and run `cd backend && python -m app.load_bbmp_data`. It keeps every incident a person submitted.

To rebuild the files from a new copy of the data pack, then retrain the classifier:

```sh
python backend/scripts/build_bbmp_data.py /path/to/civic-resolve-data
pip install -r backend/requirements-train.txt
python backend/scripts/train_classifier.py
```

### Nemotron Ultra through FCC

The assistant can run on NVIDIA's Nemotron Ultra (`nvidia/nemotron-3-ultra-550b-a55b`) through [Free Claude Code](https://github.com/Alishahryar1/free-claude-code) (FCC). FCC is a separate server that forwards requests to NVIDIA NIM. The backend calls FCC's OpenAI-compatible `/v1/chat/completions` endpoint.

1. Install FCC and start it with `fcc-server`. It listens on port 8082.
2. In FCC's Admin UI, open **Providers → NVIDIA NIM**, add an API key from [build.nvidia.com](https://build.nvidia.com/settings/api-keys), and keep `MODEL` set to `nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b`.
3. Turn on **Proxy Authentication** in FCC's Admin UI. FCC listens on every network interface by default, so without it anyone who can reach port 8082 can use your NVIDIA key. Copy the proxy token.
4. Set these for the backend:

   ```sh
   FCC_BASE_URL=http://127.0.0.1:8082   # http://host.docker.internal:8082 from Docker
   FCC_API_KEY=<FCC proxy token>
   ```

5. Restart the backend. `GET /api/v1/ai/status` reports `"provider": "fcc"`, and the assistant header shows **Nemotron Ultra · NVIDIA**.

`LLM_PROVIDER=auto` picks FCC whenever `FCC_BASE_URL` is set. Set `LLM_PROVIDER=gemini` or `openai` to switch back without removing it. If FCC is down or slow the assistant answers from the local engine. `FCC_MAX_TOKENS` (default 1024) and `FCC_TIMEOUT_SECONDS` (default 120) tune the call. Nemotron is a reasoning model; any `<think>` text in a reply is removed before it reaches the user.

On Render, FCC must run somewhere the API service can reach, such as a small VM, with Proxy Authentication on. Set `FCC_BASE_URL` and `FCC_API_KEY` on the `civicresolve-api` service. NVIDIA's free API tier is rate-limited, so it suits demos rather than heavy traffic.

### Incident API

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/incidents` | Submit a report through the pipeline |
| POST | `/api/v1/incidents/analyse` | Run the pipeline on a draft without saving |
| GET | `/api/v1/incidents` | List incidents |
| GET | `/api/v1/incidents/nearby?lat=&lng=&radius_m=` | Open incidents within a radius, nearest first (PostGIS) |
| GET | `/api/v1/incidents/{id}` | One incident |
| GET | `/api/v1/incidents/{id}/similar` | Similar incidents from the vector database |
| GET | `/api/v1/wards` | BBMP's 243 wards (no login needed) |
| GET | `/api/v1/wards/locate?lat=&lon=` | The ward a point is in (no login needed) |
| PATCH | `/api/v1/incidents/{id}` | Update status, department or officer. Authority and field officers only |

The incident endpoints need a login token. Interactive docs are at `/docs`.

### Tests

```sh
cd backend
pip install -r requirements.txt pytest httpx
python -m pytest tests
```

The tests run offline. They replace the embedding model with a small word-hashing one and the chat model with a stand-in.

They use a temporary SQLite file. To run them against PostgreSQL + PostGIS too, point `TEST_DATABASE_URL` at an empty test database (the tests delete its tables first):

```sh
TEST_DATABASE_URL=postgresql://civic:civic@127.0.0.1:5432/civic_test python -m pytest tests
```

## Run with Docker

```sh
cp docker.env.example .env      # then set SECRET_KEY, POSTGRES_PASSWORD and one model key
docker compose up --build
```

Open `http://localhost:8080`. The `web` container serves the built frontend with nginx and forwards `/api` to the `api` container. The `db` container runs PostgreSQL with PostGIS; its data is kept in the `pg_data` volume, and the vector database in the `civic_data` volume.

To load the demo logins: `docker compose exec api python -m app.seed`.

The same images run on any cloud host that runs containers. On a single VM, install Docker, clone the repository, create `.env` and run the two commands above.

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
5. Optionally set `GEMINI_API_KEY` or `OPENAI_API_KEY` on the API service for model-powered responses; both can be left unset to use the local AI engine.

Render generates the JWT `SECRET_KEY`, sets the frontend's API host, and stores SQLite data on a persistent disk. The backend's Starter instance and persistent disk are paid Render resources; the frontend static site can use Render's free static-site plan. Check Render's current pricing before applying the Blueprint. If you add a custom frontend domain, add its HTTPS origin to the comma-separated `CORS_ORIGINS` setting on the API service.

### Demo accounts and data

Citizen registration works without preloaded users. To enable the preconfigured demo logins, open the API service's Shell in Render and run `cd backend && python -m app.seed`. This seeds fixed demo credentials, so only do this for a demo deployment where those accounts are safe to expose.

Incidents are stored in the backend database and shared between users. The 552 BBMP sample incidents are inserted into an empty database on startup; set `SEED_DATASET=demo` for the original eight, or `SEED_DEMO_INCIDENTS=false` for none. `python -m app.seed` gives the demo citizen five of them and the demo field officer the South zone's active ones. Notifications are still in-memory frontend data.

### Access rules

- **SECRET_KEY is required.** The API refuses to start when it is missing, shorter than 32 characters, or the old example value from this repository, because anyone who knows it can sign a login token for any account. Generate one with `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` and put it in `backend/.env`. Render generates it automatically.
- **AI endpoints.** `POST /api/v1/ai/chat` needs a login, since each message can use a paid or rate-limited model. `POST /api/v1/ai/key` and `POST /api/v1/ai/dataset/upload` are for authority accounts only: they change the model key and what the assistant tells citizens.
- **Incident updates.** Authorities can change any field. A field officer can change only the status, and only on incidents assigned to their account. Assigning an officer by name links the incident to that officer's account when the name matches exactly one active field officer; send `officer_id` to choose the account directly.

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

### Geotagged reports: PostGIS

Every report stores its latitude and longitude. On PostgreSQL the server also enables PostGIS and gives the `incidents` and `incident_reports` tables a `geog` column: a `geography(Point, 4326)` point that the database computes from the latitude and longitude, with a GIST spatial index. It uses this to:

- find reports near a point (`GET /api/v1/incidents/nearby`), with `ST_DWithin`;
- find duplicate candidates: open incidents of the same category within `DUP_MAX_DISTANCE_M` (1,500 m) are scored even when their wording differs from the new report.

SQLite has no PostGIS, so on SQLite the same queries run in Python. Results are the same, but slower on large tables.

To use PostgreSQL locally, install it with PostGIS, for example [Postgres.app](https://postgresapp.com) on a Mac (PostGIS is included), create a database and set `DATABASE_URL` in `backend/.env`:

```sh
psql -c "CREATE DATABASE civicresolve"
```

```sh
DATABASE_URL=postgresql://<user>@127.0.0.1:5432/civicresolve
```

Or run only the database from the compose file: `docker compose up -d db`, with `POSTGRES_PASSWORD` set in the root `.env`, and publish its port by adding `ports: ["5432:5432"]` to the `db` service.

Then start the backend and load the demo logins with `PYTHONPATH=backend backend/.venv/bin/python -m app.seed`. A hosted database must offer the PostGIS extension (Render Postgres, Neon and Supabase do); the server runs `CREATE EXTENSION IF NOT EXISTS postgis` at startup.

### Maps: free OpenStreetMap, or Google Maps

The incident map and the report form's location step work out of the box with **OpenStreetMap**: no key, no account and no billing. In the report form a citizen can:

- press **Use my location** (browser GPS), which fills in the street address;
- search for a street, landmark or area (biased to Bengaluru);
- tap the map or drag the pin to the exact spot.

It then lists open incidents already reported within 300 m. The demo incidents carry the approximate centre of their locality so they appear on the map.

| Job | OpenStreetMap (default) | Google Maps (optional) |
| --- | --- | --- |
| Map | [Leaflet](https://leafletjs.com) with OpenStreetMap tiles | Maps JavaScript API |
| Search | [Photon](https://photon.komoot.io) | Places API (New) |
| Street address for a point | [Nominatim](https://nominatim.org) | Geocoding API |

The OpenStreetMap services are free, shared servers meant for light use: fine for development and demos. The app waits for a pause in typing before searching and spaces address lookups a second apart, as their [usage policies](https://operations.osmfoundation.org/policies/) ask. A public launch with many users needs a paid map provider or your own servers. The map shows the "© OpenStreetMap contributors" credit, which the data licence requires.

**Google Maps (optional).** Google finds shops and landmarks by name better, but needs a Google Cloud project with billing turned on. To use it, enable Maps JavaScript API, Places API (New) and Geocoding API, create a key restricted to your site's addresses (`http://localhost:5173/*` for development) and to those three APIs, and put it in the repository-root `.env` as `VITE_GOOGLE_MAPS_API_KEY=...`. The app then uses Google automatically; if Google rejects the key it falls back to OpenStreetMap. `VITE_MAP_PROVIDER=osm` keeps OpenStreetMap even when a key is set. The key is embedded in the page, so its website and API restrictions are what keep others from using it.
