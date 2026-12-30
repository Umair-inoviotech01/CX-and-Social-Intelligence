# Sentiment Analysis

Monorepo with a FastAPI backend, a React + Vite frontend, and Supabase SQL migrations.

## Layout

```
backend/               FastAPI app, pytest suite, backend secrets
frontend/              React + Vite UI
supabase/migrations/   SQL migrations
```

## Rules

- Secrets stay in the backend. The frontend may only use `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`.
- Every business query filters by `org_id`.
- Backend tests use pytest.
- Do only the task that is given.

## Environment

Copy the example files and fill in values. Do not commit `.env` files.

```
backend/.env.example  -> backend/.env
frontend/.env.example -> frontend/.env
```

### Backend (`backend/.env`)

| Variable | Purpose |
| --- | --- |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_SECRET_KEY` | Server-only secret key (`sb_secret_...`) |
| `DATABASE_URL` | Postgres connection string |
| `TOKEN_ENCRYPTION_KEY` | Key used to encrypt stored tokens |
| `WEBHOOK_SECRET` | Shared secret for inbound webhooks |
| `YOUTUBE_API_KEY` | YouTube Data API key |

### Frontend (`frontend/.env`)

| Variable | Purpose |
| --- | --- |
| `VITE_SUPABASE_URL` | Supabase project URL |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | Browser-safe publishable key (`sb_publishable_...`) |

## Backend

```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Run tests:

```
cd backend
pytest
```

Health check: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

## Frontend

```
cd frontend
npm install
npm run dev
```

The Vite dev server runs at [http://127.0.0.1:5173](http://127.0.0.1:5173) and proxies `/api` and `/health` to the backend.

## Migrations

Add SQL files under `supabase/migrations/`. New tables in `public` need explicit `GRANT` statements, Row Level Security, and policies before the Data API can read them. Business tables must include `org_id` and be queried with that filter.
