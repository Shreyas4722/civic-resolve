# CivicResolve

CivicResolve is a React/Vite frontend with a FastAPI backend. The original single-file prototype is preserved in `CivicResolve.html`.

## AI architecture

The backend has four AI parts, all under `backend/app/ai/`.

| Part | File | What it does |
| --- | --- | --- |
| Vector database | `vector_store.py` | One Chroma database with two collections. `civic_kb` holds the knowledge base. `complaints` holds every citizen report. Stored on disk in `CHROMA_DIR`. |
| RAG chain | `rag_chain.py` | LangChain chain for the assistant: retrieve knowledge and similar complaints, build the prompt, call the model. |
| Incident pipeline | `pipeline.py` | LangChain chain run on every new report: classify, check duplicates, prioritize, route. |
| Chat model | `llm.py` | NVIDIA Nemotron Ultra through an FCC proxy when `FCC_BASE_URL` is set, GPT when `OPENAI_API_KEY` is set, Gemini when `GEMINI_API_KEY` is set. With none set the assistant uses the local engine. |

**What happens to a report.** `POST /api/v1/incidents` runs the pipeline. The duplicate step searches the `complaints` collection for open incidents of the same category and scores each match from text similarity, distance and time. A report that scores above `DUP_THRESHOLD` is merged into the existing incident, which raises its report count and priority. Otherwise a new incident is opened. The report is saved in SQL and embedded into the vector database either way, and the original report is kept after a merge.

**Embeddings** use Chroma's bundled all-MiniLM-L6-v2 model on the CPU. No key is needed and no text leaves the server.

The weights and thresholds for duplicate detection and priority are settings in `backend/app/config.py` and can be overridden with environment variables.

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
| GET | `/api/v1/incidents/{id}` | One incident |
| GET | `/api/v1/incidents/{id}/similar` | Similar incidents from the vector database |
| PATCH | `/api/v1/incidents/{id}` | Update status, department or officer. Authority and field officers only |

All of them need a login token. Interactive docs are at `/docs`.

### Tests

```sh
cd backend
pip install -r requirements.txt pytest httpx
python -m pytest tests
```

The tests run offline. They replace the embedding model with a small word-hashing one and the chat model with a stand-in.

## Run with Docker

```sh
cp docker.env.example .env      # then set SECRET_KEY and one model key
docker compose up --build
```

Open `http://localhost:8080`. The `web` container serves the built frontend with nginx and forwards `/api` to the `api` container. The SQLite database and the vector database are kept in the `civic_data` volume.

To load the demo logins: `docker compose exec api python -m app.seed`.

The same two images run on any cloud host that runs containers. On a single VM, install Docker, clone the repository, create `.env` and run the two commands above.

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

Incidents are stored in the backend database and shared between users. Eight demo incidents are inserted into an empty database on startup; set `SEED_DEMO_INCIDENTS=false` to turn that off. Notifications are still in-memory frontend data.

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

### Google Maps

For local development, set `VITE_GOOGLE_MAPS_API_KEY` in the repository-root `.env` file and restart Vite. The root `.env` is ignored by Git. For Render, enter the key as the `VITE_GOOGLE_MAPS_API_KEY` environment variable for `civicresolve-frontend`; Vite needs it at build time.

Vite embeds `VITE_` variables in the frontend bundle, so this key is visible to browser users and is not a server-side secret. Use a demo key restricted to the deployed site referrers and the Maps JavaScript API, and configure appropriate quotas in Google Cloud. Google may require billing to be enabled for Maps usage; configure that yourself. The app does not create keys or enable billing.

Incidents without valid latitude/longitude are not placed on the map. The report form sends the latitude and longitude it collects, and the incident API stores them with each incident. The demo incidents have no coordinates. Do not infer coordinates from the incident's address text without geocoding it.
