# Kings Analytics Dashboard

A Canvas LMS analytics platform that gives teachers real-time visibility into student progress, assignment submissions, and course performance across Kings school.

## Features

- **Course overview** with summary statistics (completion rates, on-time submission, average scores)
- **Student activity matrix** showing per-student submission status and grades
- **Background sync** pulls data from Canvas on a configurable schedule
- **Admin dashboard** for managing users and controlling which courses are visible
- **Pluggable integrations** for third-party platforms (Gradeo, EdStem)

## Tech stack

| Layer | Technology |
|-------|-----------|
| Frontend | React 18, TypeScript, Vite, TailwindCSS, TanStack Query |
| Backend | FastAPI (async), SQLAlchemy 2.0, Alembic |
| Database | PostgreSQL 16 |
| Auth | Supabase JWT (production) / bypass mode (local dev) |
| Hosting | Vercel (frontend), Render (backend), Supabase (database) |
| CI | GitHub Actions |

## Quick start (local)

**Prerequisites:** Docker Desktop

```bash
python run_local.py
```

This prompts for your Canvas credentials, writes `.env`, starts Docker Compose, runs migrations, and opens the app.

**Or manually:**

```bash
cp .env.example .env        # fill in values
docker compose up -d db
docker compose run --rm backend alembic upgrade head
docker compose up backend frontend
```

- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000/api`
- Swagger docs: `http://localhost:8000/docs`

### Without Docker

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload

# Frontend
cd frontend
npm install
npm run dev
```

## Environment variables

### Backend

| Variable | Description | Example |
|----------|-------------|---------|
| `DATABASE_URL` | Postgres connection string (must use `postgresql+asyncpg://`) | `postgresql+asyncpg://kings:kings@db:5432/kings_analytics` |
| `CANVAS_API_URL` | Canvas instance URL | `https://kings.instructure.com` |
| `CANVAS_API_TOKEN` | Canvas API access token | |
| `CORS_ORIGINS` | Comma-separated allowed origins | `http://localhost:5173` |
| `AUTH_MODE` | `local` or `supabase` | `local` |
| `SUPABASE_URL` | Supabase project URL (when `AUTH_MODE=supabase`) | `https://xxx.supabase.co` |
| `LOCAL_DEV_USER_EMAIL` | Dev user email (when `AUTH_MODE=local`) | `admin@local.dev` |
| `LOCAL_DEV_USER_ROLE` | Dev user role (when `AUTH_MODE=local`) | `admin` |
| `SYNC_INTERVAL_HOURS` | Background sync interval | `24` |
| `STUDY_FOCUS_API_KEY` | Shared secret for the study focus integration (at least 32 random characters); empty keeps it disabled | |

### Frontend

| Variable | Description | Example |
|----------|-------------|---------|
| `VITE_API_BASE_URL` | Backend API URL | `/api` (dev) or `https://your-app.onrender.com/api` (prod) |

See `.env.example` for defaults.

## Testing

```bash
# Backend
cd backend && pytest

# Frontend
cd frontend && npm test
```

CI runs both suites on every PR and push to `main`.

## API routes

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/health` | Health check |
| `GET` | `/api/auth/me` | Current user |
| `GET` | `/api/courses` | List courses with stats |
| `GET` | `/api/courses/:id` | Course detail |
| `GET` | `/api/courses/:id/matrix` | Student activity matrix |
| `GET` | `/api/sync/status` | Latest sync status |
| `POST` | `/api/sync/trigger` | Trigger manual sync |
| `GET` | `/admin/users` | List app users |
| `POST` | `/admin/users` | Add user |
| `DELETE` | `/admin/users/:email` | Remove user |
| `GET` | `/admin/whitelist` | List whitelisted courses |
| `POST` | `/admin/whitelist` | Add course to whitelist |
| `DELETE` | `/admin/whitelist/:id` | Remove from whitelist |
| `POST` | `/api/integrations/study-focus` | Weakest Gradeo topics per student (server-to-server, see below) |

## Study focus integration

`POST /api/integrations/study-focus` lets the Kings-Talloc server ask, for up to 60 student emails, which Gradeo topics each student is weakest in. It is read-only and server-to-server: it does not use the browser sign-in, and `AUTH_MODE` does not affect it.

- **Returns**, per matched email (lower-cased, in request order): up to 5 weakest topics (topic, syllabus, score %, predicted band, confidence, exam and part counts, marks available) and, per topic, up to 2 lowest-scoring question parts (exam, question, part, mark, marks available, outcomes, link). `last_result_at` is the latest exam date (exam session end date, else start date) among the results used, or `null` when none has a date. Emails with no single matching student in a whitelisted course are listed under `unmatched`.
- **Which results count**: only Gradeo classes mapped to a whitelisted course (in `gradeo_class_mappings`, one of the student's own whitelisted courses) are used. A whitelisted course without a mapping contributes nothing. This is stricter than the dashboard's topic bands, which also fall back to classes found through imported results. Each exam sitting counts, so a bank question that appears in two exams counts twice.
- **Numbers**: a question part tagged with several topics has its mark and marks split equally between them, as on the dashboard. `score_pct` is rounded to one decimal place for display; the predicted band and confidence are worked out from the unrounded score.
- **Never returns** student names, SIS ids, any email other than the ones asked for, marker feedback or marker names, class averages, or anything about students who were not asked for. Responses (including errors) are sent with `Cache-Control: no-store`, validation errors list only field locations and messages (never the submitted values), and the server logs only counts, timing and error class names.
- **Key**: set `STUDY_FOCUS_API_KEY` to at least 32 random characters (for example `python -c "import secrets; print(secrets.token_urlsafe(48))"`) in the backend environment, and give the same value to the Talloc server, which sends it in the `X-Integration-Key` header. Surrounding whitespace is trimmed. A missing or wrong key gets `401`. The key is checked before the request body is read.
- **Disabled until the key is set**: while `STUDY_FOCUS_API_KEY` is empty or shorter than 32 characters the route answers `503` to everyone (a too-short key logs one warning, without the key).
- **Limits**: request bodies over 16 kB get `413`; a database failure gets `500 {"detail": "Study focus is unavailable"}`.

## Database migrations

```bash
cd backend
alembic upgrade head          # apply all
alembic downgrade -1          # rollback one
alembic revision -m "desc"   # create new
```

Migrations run automatically on deploy (the Dockerfile runs `alembic upgrade head` before starting the server).

## Deployment

Both services auto-deploy from `main` via their respective platform integrations.

### Backend (Render)

Render reads `render.yaml` and deploys the Docker image from `backend/`. Set the environment variables listed above in the Render dashboard. Health check endpoint: `/api/health`.

### Frontend (Vercel)

Vercel reads `vercel.json`, builds the Vite SPA from `frontend/`, and serves it with SPA rewrites. Set `VITE_API_BASE_URL` in Vercel project settings.

### Database (Supabase)

Create a Supabase project and use its Postgres connection string as `DATABASE_URL`. Keep the `postgresql+asyncpg://` prefix and `?ssl=require` suffix. Alembic handles all schema management — no Supabase migrations needed.

## Project structure

```
├── backend/
│   ├── app/
│   │   ├── api/routes/       # FastAPI route handlers
│   │   ├── canvas/           # Canvas API client
│   │   ├── integrations/     # Third-party platform plugins
│   │   ├── models/           # SQLAlchemy models
│   │   └── sync/             # Background sync engine
│   ├── alembic/              # Database migrations
│   └── tests/
├── frontend/
│   └── src/
│       ├── components/       # React components
│       ├── pages/            # Route pages
│       └── services/         # API client & hooks
├── docker-compose.yml        # Local dev environment
├── render.yaml               # Render deployment config
└── vercel.json               # Vercel deployment config
```
