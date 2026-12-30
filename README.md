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
| `GBP_MODE` | `mock` (default) or `live` |
| `GOOGLE_OAUTH_CLIENT_ID` | Google OAuth client ID |
| `GOOGLE_OAUTH_CLIENT_SECRET` | Google OAuth client secret |
| `GOOGLE_OAUTH_REDIRECT_URI` | Backend callback URL registered with Google |
| `GOOGLE_OAUTH_SUCCESS_URL` | Frontend URL after Google consent |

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

After signing up in the UI, seed that user as admin of the test organization:

```
cd backend
python seed.py --email you@example.com
```

## Frontend

```
cd frontend
npm install
npm run dev
```

The Vite dev server runs at [http://127.0.0.1:5173](http://127.0.0.1:5173) and proxies `/api` and `/health` to the backend.

## Webhooks and token vault

`POST /webhooks/{provider}` accepts the generic `test` provider. Sign the raw JSON body with HMAC SHA-256 using `WEBHOOK_SECRET` and send the hex digest in `X-Webhook-Signature`. Each `provider` + `event_id` is stored once and queued.

OAuth tokens are encrypted with Fernet using `TOKEN_ENCRYPTION_KEY` in `app.token_vault` (`save_token`, `read_token`, `delete_token`). Tokens are never returned to the frontend.

`POST /oauth/google/start` begins Google OAuth for `https://www.googleapis.com/auth/business.manage` with offline access. `GET /oauth/google/callback` checks the stored `state`, exchanges the code, and saves the token bundle through the vault. The browser never receives access or refresh tokens. Set `GBP_MODE=live` to use `LiveGbpClient`; the default remains mock data.

## Migrations

Add SQL files under `supabase/migrations/`. New tables in `public` need explicit `GRANT` statements, Row Level Security, and policies before the Data API can read them. Business tables must include `org_id` and be queried with that filter.
