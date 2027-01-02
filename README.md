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
| `MEDIA_ANALYZER` | `local` (default), `google`, or `unconfigured` |
| `TESSERACT_CMD` | Optional path to the Tesseract binary |
| `YOLO_MODEL` | Ultralytics model path, default `yolov8n.pt` |
| `FFMPEG_PATH` | Optional path to ffmpeg for video keyframes |
| `MEDIA_KEYFRAME_FPS` | Keyframes extracted per second of video |
| `MEDIA_MAX_KEYFRAMES` | Maximum keyframes analyzed per video |
| `WHISPER_MODEL` | faster-whisper model name, default `small` |
| `WHISPER_DEVICE` | `cpu` (default) or `cuda` |
| `WHISPER_COMPUTE_TYPE` | CTranslate2 compute type, default `int8` |
| `SENTIMENT_PROVIDER` | `mock` (default) or `gemini` |
| `THEME_PROVIDER` | `mock` (default) or `gemini` |
| `GEMINI_API_KEY` | Gemini API key, backend only |
| `GEMINI_MODEL` | Gemini model name, default `gemini-3.5-flash-lite` |
| `GEMINI_FAKE_DATA_ONLY` | When true (default), real mention text is not sent to Gemini |
| `STACKEXCHANGE_KEY` | Optional Stack Exchange API key. Raises the shared daily quota |
| `STACKEXCHANGE_SITE` | Default Stack Exchange site, `stackoverflow` |
| `SCRAPER_ALLOWED_DOMAINS` | Comma-separated hosts the Playwright web connector may open |
| `SCRAPER_DELAY_SECONDS` | Pause between scraped pages, default `1` |
| `SCRAPER_TIMEOUT_MS` | Playwright navigation timeout, default `15000` |
| `SCRAPER_MAX_PAGES` | Maximum pages followed per web sync, default `3` |
| `MEDIA_DOWNLOAD_TIMEOUT_SECONDS` | Timeout for mention media downloads, default `20` |

### Frontend (`frontend/.env`)

| Variable | Purpose |
| --- | --- |
| `VITE_SUPABASE_URL` | Supabase project URL |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | Browser-safe publishable key (`sb_publishable_...`) |

## Setup

1. Create a Supabase project and apply every SQL file in `supabase/migrations/` in filename order.
2. Create a private Storage bucket named `media-assets`.
3. Copy the example env files and fill in values. Do not commit `.env` files.
4. Install Tesseract OCR and ffmpeg if you will run local media analysis.
5. Start the backend, worker, and frontend.

### Backend

```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
uvicorn app.main:app --reload --port 8000
```

In a second terminal, start the worker so queued sync and media-analysis jobs run:

```
cd backend
.venv\Scripts\activate
python worker.py
```

Run tests:

```
cd backend
pytest
```

The suite includes end-to-end pipeline tests: media upload, analysis, transcript match against a saved listening query, mention sentiment, and alert evaluation. A second pipeline covers source sync, downloaded mention media, search across transcripts, mock sentiment, and alerts. Cohort comparison covers competitive, consumer, product, and location tabs, source-mention links, formula-safe CSV export, role permissions, and organization isolation.

Health check: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

Sign up in the UI, then seed that user as admin of the test organization:

```
cd backend
python seed.py --email you@example.com
```

### Frontend

```
cd frontend
npm install
npm run dev
```

The Vite dev server runs at [http://127.0.0.1:5173](http://127.0.0.1:5173) and proxies backend routes such as `/api`, `/health`, `/media`, `/mentions`, `/listening-queries`, `/sentiment`, `/alerts`, and `/alert-rules`. Set `BACKEND_URL` if the API is not on `http://127.0.0.1:8000`.

## Webhooks and token vault

`POST /webhooks/{provider}` accepts the generic `test` provider. Sign the raw JSON body with HMAC SHA-256 using `WEBHOOK_SECRET` and send the hex digest in `X-Webhook-Signature`. Each `provider` + `event_id` is stored once and queued.

OAuth tokens are encrypted with Fernet using `TOKEN_ENCRYPTION_KEY` in `app.token_vault` (`save_token`, `read_token`, `delete_token`). Tokens are never returned to the frontend.

`POST /oauth/google/start` begins Google OAuth for `https://www.googleapis.com/auth/business.manage` with offline access. `GET /oauth/google/callback` checks the stored `state`, exchanges the code, and saves the token bundle through the vault. The browser never receives access or refresh tokens. Set `GBP_MODE=live` to use `LiveGbpClient`; the default remains mock data.

## Listening sources

The YouTube Data API connector is unchanged. Add a YouTube keyword, channel, or video URL on Sync health.

Other collectors:

- **Hacker News** uses the official Firebase API (`https://hacker-news.firebaseio.com/v0/`). The published docs currently list no rate limit. Each sync still caps story and comment reads and pauses between item requests. Query `new`, `top`, `best`, a keyword, or `item:ID`. Posts and comments are stored.
- **Stack Exchange** uses API 2.3. Honor `backoff`, stay under 30 requests/second, and avoid repeating the same request more than once a minute. Unauthenticated quota is shared per IP; `STACKEXCHANGE_KEY` raises the daily quota (default 10,000 with a key). Query a keyword, or `site:stackoverflow keyword`. Questions, answers, and comments keep the original post URL, author name, and author profile link. The Mentions screen attributes Stack Exchange content under CC BY-SA.
- **RSS** reads a public RSS or Atom feed URL for blogs and news.
- **Web** uses Playwright for hosts listed in `SCRAPER_ALLOWED_DOMAINS`. The query is a URL, optionally with `| item=... | text=... | author=... | date=... | next=... | type=blog`. The connector reads `robots.txt`, waits between pages, and times out. It does not log in, solve CAPTCHAs, or bypass blocks. `youtube.com`, `reddit.com`, and private network addresses are blocked, including after redirects.
- **Reddit** is registered but disabled. Live collection needs approved Reddit Data API credentials and OAuth. Import a CSV meanwhile with `external_id` and `text`, plus optional `author`, `date`, `url`, `type`, and `media_links`.

Every stored item keeps `external_id`, source, type (`post`, `comment`, `feedback`, or `blog`), author, text, date, URL, and media links. Duplicates are skipped by `(org_id, source_id, external_id)`.

Images, audio, and video are downloaded only from Hacker News, Stack Exchange, RSS, allowlisted web pages, and CSV imports. YouTube media is not downloaded. Files must match the existing type and size limits, then they are linked to the mention and queued on the media analysis pipeline.

Mentions search covers mention text, OCR, and transcripts. Logo search matches uploaded reference logos against collected media. Mentions and Trends can filter by source, type, and date. Sync health shows the last run error for each source.

## Media analysis

Image and video assets are analyzed through the `Analyzer` interface (`detect_text`, `detect_objects`, `detect_logos`). The default local implementation uses:

- OCR: Tesseract via `pytesseract`
- Objects: Ultralytics YOLO
- Logos: OpenCV ORB feature matching against reference logos uploaded to `POST /media/logos`

`GoogleVisionAnalyzer` implements the same interface so Google Cloud Vision can replace the local detectors later. Set `MEDIA_ANALYZER=google` after that adapter is configured.

Video keyframes are extracted with ffmpeg. Each finding keeps `start_sec` and `end_sec` from the source frame. Keyframes are stored privately so the evidence viewer can draw detection boxes on them.

Audio files and video soundtracks are transcribed with faster-whisper (`small` by default). Audio is decoded with ffmpeg to 16 kHz mono samples before transcription. Each transcript segment is saved as a `transcript` finding with start and end times.

The Media evidence viewer plays the asset, draws OCR/logo/object boxes on images and keyframes, jumps the player when a transcript segment is clicked, and lets reviewers confirm or reject a finding. Each confirm or reject writes an org-scoped audit log entry.

Listening queries support AND, OR, NOT, parentheses, and quoted phrases. The backend parser compiles a tsquery that is always bound as a SQL parameter. Matches search mention text, OCR findings, and transcripts. The Listening screen can preview and save a query.

Each mention stores `sentiment_label`, `sentiment_score`, `sentiment_topic`, and `sentiment_provider` through the `SentimentProvider` interface (`MockProvider` or `GeminiProvider`). When `SENTIMENT_PROVIDER=gemini` and `GEMINI_FAKE_DATA_ONLY=false`, real mention text is scored with Gemini. When fake-data-only is true, only canned sample text is sent to Gemini and real mentions stay on the mock provider. Reviewers can correct a label, and Trends charts volume and sentiment by day, source, and query.

The Tags screen manages org-scoped tags (`brand`, `competitor`, `product`, `location`, `theme`, `cohort`), keyword rules, and mention assignments. Sample tags are labelled `Sample …` and are not live brand data. The worker tags old and new mentions from every source with whole-word rules, skips duplicate assignments, and leaves a manually removed tag removed. Adding or removing a mention tag writes an audit log entry.

Themes are extracted through the `ThemeProvider` interface (`KeywordMockThemeProvider` or `GeminiThemeProvider`). Keyword mock is the default. When `THEME_PROVIDER=gemini` and `GEMINI_FAKE_DATA_ONLY=false`, real mention text is sent to Gemini. When fake-data-only is true, real mentions stay on the keyword mock and Gemini sees only canned sample text. Similar theme names are merged. The Themes screen lists each theme with real example mentions, and lets reviewers rename or approve a theme.

The Compare screen compares 2 to 4 cohorts by brand, competitor, product, location, source, or date range. Competitive, Consumer, Product, and Location tabs use the same comparison service. Each cohort reports volume, share of voice, sentiment split, top themes, sample size, and links to source mentions. Sample size is the mention count. A warning appears when a cohort has fewer than 30 mentions. Empty cohorts stay in the result with zero volume. CSV export prefixes cells that start with `=`, `+`, `-`, or `@` so spreadsheet formulas are not executed. Mock sentiment and sample tags are labelled on screen.

Alert rules cover new listening matches, a volume spike (today against the previous 7-day average, with a minimum count), and negative share above a threshold. The worker evaluates enabled rules after each source sync and skips duplicate fingerprints. The Alerts screen lists in-app alerts and shows reputation shares with the formula written on the page:

- positive share = positive / (positive + neutral + negative)
- neutral share = neutral / (positive + neutral + negative)
- negative share = negative / (positive + neutral + negative)

Ultralytics YOLO is licensed under **AGPL-3.0**. Using it in this project is subject to that license, including source-offer obligations if you distribute or run a networked service based on the AGPL-covered code.

## Known limits

- Local media analysis needs Tesseract, ffmpeg, and faster-whisper. The first transcription downloads the `small` Whisper model.
- YOLO/torch can fail to load on Windows when the paging file is too small. Restart the worker after that failure before retrying analysis.
- Gemini free-tier mode (`GEMINI_FAKE_DATA_ONLY=true`) scores real mentions with `MockProvider` and sends only canned sample text to Gemini.
- Theme extraction uses the same free-tier rule: real mentions stay on `KeywordMockThemeProvider`, and Gemini sees only canned sample text.
- Set `GEMINI_FAKE_DATA_ONLY=false` to score real mention text and extract real themes with Gemini.
- Default modes are mock: `GBP_MODE=mock`, `SENTIMENT_PROVIDER=mock`, and `THEME_PROVIDER=mock`. Live Google Business Profile needs OAuth credentials and `GBP_MODE=live`.
- Rank tracking uses the mock provider or CSV import. A paid rank API is not required for the current modules.
- Browser roles cannot read business tables. Row Level Security is enabled and the backend uses the service role with an `org_id` filter on every business query.
- Media preview links are signed URLs that expire after 60 seconds.
- The listening parser accepts AND, OR, NOT, parentheses, and quoted phrases. It rejects SQL and tsquery metacharacters.
- New-match alert rules snapshot existing matches when the rule is saved, so only later matches raise an alert. Duplicate alert fingerprints are skipped.
- The worker evaluates alerts after each source sync and after each media analysis job. Media analysis refreshes query matches when an asset becomes ready.
- The worker applies tag rules after each source sync, CSV import, and media analysis job. Whole-word matching covers mention text, OCR, and transcripts. Duplicate mention tags are skipped, and a manually removed tag stays removed.
- Apply migrations through `012_tags.sql` before using the tag manager.
- Apply `013_themes.sql` before extracting themes. The worker extracts themes after source sync, CSV import, and media analysis, then merges similar names.
- Cohort comparison uses active tag assignments, source type, or mention dates. Share of voice is each cohort’s volume divided by the combined volume of the compared cohorts. Sample-size warnings use a threshold of 30 mentions. Comparison CSV export neutralizes formula prefixes.
- Sentiment still defaults to `MockProvider`. Gemini scores real mentions only when `SENTIMENT_PROVIDER=gemini` and `GEMINI_FAKE_DATA_ONLY=false`.
- Hacker News keyword search is local over the latest new, top, or best stories because the official API has no search endpoint.
- The Playwright web connector needs Chromium (`python -m playwright install chromium`) and a non-empty `SCRAPER_ALLOWED_DOMAINS` list.
- Reddit live sync stays disabled until approved API credentials exist. CSV import is the supported path until then.

## Migrations

Add SQL files under `supabase/migrations/`. New tables in `public` need explicit `GRANT` statements, Row Level Security, and policies before the Data API can read them. Business tables must include `org_id` and be queried with that filter.
