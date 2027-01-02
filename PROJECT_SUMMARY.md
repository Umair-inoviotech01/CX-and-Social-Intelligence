# Project Summary

This document explains what the Sentiment Analysis project is, what has been built, what happens when you run it, and how to check that each part is working.

It is written for both technical and non-technical readers.

---

## 1. Project Overview

This project is a web app for **customer experience and social listening**, plus **Google Business Profile (GBP) and local SEO** tools.

In plain English, it helps a business:

- Collect public comments and mentions, especially from YouTube
- Search and review those mentions
- Upload images, videos, and audio, then extract text, objects, logos, and speech
- Save listening queries such as `"table for two" OR coffee`
- Score whether a mention is positive, neutral, or negative
- Raise in-app alerts when matches, volume, or negative sentiment change
- Monitor locations, reviews, listings, ranks, and reports for local SEO

The product is a **monorepo** with three main parts:

| Part | What it is |
| --- | --- |
| `frontend/` | The website people log into (React + Vite) |
| `backend/` | The API and background worker (Python + FastAPI) |
| `supabase/migrations/` | The database setup (Postgres on Supabase) |

Secrets such as API keys stay on the backend. The browser only uses the public Supabase URL and publishable key.

Every business record belongs to an organization (`org_id`). One organization’s data is not shown to another organization.

---

## 2. Work Done So Far

### 2.1 Accounts, roles, and safety

- Login and signup with Supabase Auth
- Roles: **admin**, **manager**, **agent**, **viewer**
- The API checks the login token and the `X-Org-Id` header on each request
- Audit log entries for important actions
- Row Level Security is on; the browser cannot read business tables directly
- OAuth tokens are encrypted in a token vault and never returned to the frontend

### 2.2 Mentions and sync

- Sources can be added and synced
- A background worker reads jobs from a Postgres queue (`pgmq`)
- Mentions are stored with author, text, date, and source URL
- Mentions can be searched by text and date
- Sync health shows last run status, including failures

**Connectors**

| Source type | What it does | Data |
| --- | --- | --- |
| `sample` | Loads fixed demo mentions | Mock / placeholder |
| `youtube` | Uses **YouTube Data API v3** to fetch video comments | Real YouTube data, if `YOUTUBE_API_KEY` is set |

YouTube sources can target:

- a **keyword** search
- a **channel** (`@handle`, channel ID, or channel URL)
- a **video URL**

The connector searches or resolves that target, then reads comment threads. Existing keyword sources still work.

### 2.3 Google Business Profile and local SEO

These screens are built and usable:

- Locations tree: brand, region, store
- Review inbox with replies
- Daily metrics chart
- Master listing editor and comparison against Google values
- Listing change flow: draft → pending → approved/rejected → published/failed
- Approval queue
- Rank keywords, geo rank checks, and CSV import
- Reports per location, with CSV export
- Google OAuth start/callback routes for live GBP access

**Real vs mock for GBP**

| Area | Current default | Notes |
| --- | --- | --- |
| GBP locations, reviews, metrics, listing publish | **Mock** (`GBP_MODE=mock`) | Sample brand **Northstar Coffee** is labeled as sample data |
| Live Google Business Profile | Built, not active by default | Needs Google OAuth client ID/secret and `GBP_MODE=live` |
| Rank tracking | **Mock provider** or CSV import | A paid rank API such as DataForSEO is **not** required for the current modules |

### 2.4 Media analysis

- Upload image, video, or audio to a private Storage bucket (`media-assets`)
- Preview with short-lived signed URLs (about 60 seconds)
- One analysis job is queued per upload
- Local analysis can extract:
  - on-screen text (Tesseract OCR)
  - objects (Ultralytics YOLO)
  - logos (OpenCV matching against uploaded reference logos)
  - video keyframes (ffmpeg)
  - speech transcripts with start and end times (faster-whisper)
- Evidence viewer: play the file, see boxes, click a transcript line to jump in time, confirm or reject a finding

**Real vs mock for media**

| Area | Data |
| --- | --- |
| Uploaded files and stored findings | Real, once analysis succeeds |
| Local OCR / YOLO / logos / Whisper | Real local processing, if Tesseract, ffmpeg, and the Python packages are installed |
| Google Cloud Vision | Interface exists, **not configured**; it currently returns “not configured” |

YOLO is licensed under **AGPL-3.0**. That license note is in the README.

### 2.5 Listening, sentiment, trends, and alerts

- Listening query builder with AND, OR, NOT, parentheses, and quoted phrases
- Matches search mention text, OCR text, and transcripts
- Sentiment labels on mentions: positive, neutral, negative, plus score, topic, and provider
- Manual sentiment correction
- Trend charts by day, source, and saved query
- Alert rules:
  - new listening matches
  - volume spike (today vs the previous 7-day average, with a minimum count)
  - negative share above a threshold
- In-app alerts and a reputation summary with the formula written on screen

**Real vs mock for sentiment**

| Setting | Behavior |
| --- | --- |
| `SENTIMENT_PROVIDER=mock` (default) | Keyword-based scoring on the real mention text |
| `SENTIMENT_PROVIDER=gemini` and `GEMINI_FAKE_DATA_ONLY=true` (default) | Real mentions are still scored with the mock provider; only canned sample text is sent to Gemini |
| Gemini with fake-data-only turned off | Would send real text to Gemini; this is not the current default |

### 2.6 User interface

The logged-in app has a sidebar and top bar. Screens:

**Overview**

- Mentions
- Listening
- Trends
- Alerts
- Media
- Sync health

**GBP Monitor**

- Locations
- Reviews
- Metrics

**Listings**

- Listings
- Approvals

**Local SEO**

- Ranks
- Reports

Each screen shows loading, empty, and error states where those cases apply.

### 2.7 Tests and docs

- Backend tests use pytest, including an end-to-end pipeline test: upload media → analyse → transcript match → sentiment → alert
- Tests also cover roles and organization isolation
- README covers setup, environment variables, and known limits

---

## 3. What Happens When You Run It

You need three processes:

1. **Backend API** — answers the website
2. **Worker** — runs queued sync and media-analysis jobs
3. **Frontend** — the website in the browser

Default README ports are frontend `5173` and backend `8000`. On this machine those ports were already in use, so the running session has used:

- Website: [http://127.0.0.1:15173](http://127.0.0.1:15173)
- API health: [http://127.0.0.1:18080/health](http://127.0.0.1:18080/health)

### Step-by-step flow

1. **You open the website.**  
   If you are not logged in, you see the login / signup page.

2. **You sign in.**  
   The browser talks to Supabase Auth. After login, the website asks the backend `GET /api/me` for your organizations and role.

3. **If your user is not in an organization,** the page says to run the seed script.  
   Example: `python seed.py --email you@example.com` makes that user an admin of **Test Organization**.

4. **You land in the dashboard.**  
   The sidebar lists the screens. The top bar shows your email, role, organization picker, and Log out.

5. **You open Sync health and add a source.**  
   For YouTube, choose Keyword, Channel, or Video URL. The backend stores the source for your organization only.

6. **You click Sync.**  
   The API queues a job. The worker:
   - calls the sample connector or YouTube Data API v3
   - saves new mentions
   - scores missing sentiment
   - refreshes listening matches
   - evaluates alert rules

7. **You open Mentions.**  
   You see collected comments with sentiment. You can search, filter by date, open the YouTube source link, and correct a label if your role allows it.

8. **You can then use the rest of the product:**
   - Listening: preview and save a query
   - Trends: see volume and sentiment charts
   - Alerts: create rules, evaluate, read alerts, view reputation shares
   - Media: upload a file, wait for the worker, open the evidence viewer
   - GBP / listings / ranks / reports: review locations, reply to reviews, compare listings, check ranks, export reports

9. **Behind the scenes on every business request:**  
   the backend verifies the login, checks organization membership, and filters by `org_id`.

If the **worker is not running**, the website can still load, but Sync will stay queued and media will stay in `queued` / `processing`.

---

## 4. What We Can Do After Running the Project

Use this checklist to confirm the main flows. Log in as an admin or manager unless a step says otherwise.

### A. Startup checks

1. Open the API health URL. You should see `"status": "ok"`.
2. Open the website and sign in.
3. Confirm the organization picker shows **Test Organization** (or your org).
4. Confirm Sync health shows **YouTube API: connected** if the YouTube key is set.

### B. Mentions and YouTube

1. Open **Sync health**.
2. Add a YouTube **keyword** source, click **Sync**, and wait until last run is `succeeded`.
3. Add a YouTube **channel** source such as `@TED`, sync it, and confirm success.
4. Add a YouTube **video URL**, sync it, and confirm success.
5. Open **Mentions**. New comments should appear. Click **Source** to open the YouTube comment.
6. Search for a word from a comment and confirm the list filters.
7. Change a sentiment label with Positive / Neutral / Negative and confirm it stays corrected.

If YouTube sync fails, read the error on Sync health. Common causes: missing API key, quota, or comments disabled on a video.

### C. Listening, trends, and alerts

1. Open **Listening**. Preview a query such as `coffee OR tea`, then save it.
2. Open the saved query and confirm matches from mentions, OCR, or transcripts if those exist.
3. Open **Trends** and confirm charts load for the selected dates.
4. Open **Alerts**. Create a rule, click evaluate if available, and confirm the reputation formula is shown:
   - positive share = positive / (positive + neutral + negative)
   - neutral share = neutral / (positive + neutral + negative)
   - negative share = negative / (positive + neutral + negative)

Note: a **new matches** rule snapshots matches that already exist when the rule is saved. Only later matches raise that alert.

### D. Media

1. Open **Media**.
2. Upload a short image, then a short audio or video file.
3. Wait until status becomes `ready` or `failed`. The worker must be running.
4. Open the asset. For images/videos, look for OCR, object, or logo findings. For audio/video, look for transcript lines.
5. Play the file, click a transcript line, and confirm or reject a finding.

If analysis fails, the asset should show an error instead of hanging forever. Local analysis needs Tesseract and ffmpeg. The first Whisper run may download the `small` model.

### E. GBP, listings, and local SEO

These screens currently use **mock GBP data** unless live mode is configured.

1. **Locations:** the tree should show Northstar Coffee brand / region / store, labeled as sample data.
2. Click **Sync** on the GBP bar and confirm last status succeeds.
3. **Reviews:** open a review and submit a reply. Status should move through the reply flow.
4. **Metrics:** pick a date range and confirm the chart loads.
5. **Listings:** compare master data with Google values and create a draft change.
6. **Approvals:** submit, then approve or reject as admin/manager.
7. **Ranks:** add a keyword, run a check or import CSV, and confirm results. Mock results are labeled as sample.
8. **Reports:** open a location report and download CSV.

### F. Permissions

1. A **viewer** should be able to read screens, but not upload media, save queries, create alert rules, or sync sources.
2. Switching to another organization, or sending another org’s ID, should not show the first organization’s data.

### G. Automated tests

From `backend/`:

```
pytest
```

The suite should pass without calling live YouTube or Gemini. It includes the media → listening → sentiment → alert pipeline, plus role and organization isolation checks.

---

## 5. Current Status & Next Steps

### Working now

- Login, roles, organization isolation, and audit logging
- Sample and YouTube mention sync, including keyword, channel, and video targeting
- Mentions search and sentiment display / correction
- Listening queries, trends, alerts, and reputation summary
- Media upload, local analysis pipeline, transcription, and evidence viewer
- GBP monitor, listing optimization, ranks, and reports on mock/sample data
- Google OAuth routes and live GBP client code, ready when credentials are added
- README, pytest suite, and GitHub repo: [CX-and-Social-Intelligence](https://github.com/Umair-inoviotech01/CX-and-Social-Intelligence)

### Using real data

- Supabase login and database
- YouTube comments, when the API key is configured and sync succeeds
- Uploaded media files and analysis findings, when local tools succeed
- Mentions, queries, alerts, and audit rows stored for the organization

### Using mock or placeholder data

- GBP locations, reviews, metrics, and listing publish (`GBP_MODE=mock`)
- Rank checks from the mock provider
- Sample mention connector
- Default sentiment scoring (`SENTIMENT_PROVIDER=mock`)
- Gemini free-tier path, which does not send real mention text
- Google Cloud Vision adapter, which is not configured

### Pending / not finished for live production use

- Live Google Business Profile: OAuth client ID/secret are not configured in the current health check, and `GBP_MODE` defaults to mock
- Gemini live scoring of real mentions: no Gemini key is configured, and fake-data-only is the default
- Google Cloud Vision as a replacement analyzer
- A paid rank API (not required for the current modules)
- Mentions cards still show author, text, date, source link, and sentiment; they do not show channel or video title on the card itself

### Known issues and limits

- The **worker must be running** for sync and media analysis
- Local media analysis needs **Tesseract**, **ffmpeg**, and faster-whisper
- On Windows, YOLO/torch can fail if the paging file is too small; restart the worker after that failure
- YouTube sync can fail on quota errors or videos with comments disabled
- Media preview links expire after about 60 seconds
- New-match alerts ignore matches that already existed when the rule was created
- Ports `8000` and `5173` may already be taken on a shared machine; use other ports and set `BACKEND_URL` for Vite
- Sync health can show **degraded** if any past sync run failed, even when newer runs succeed

### Sensible next steps

1. Keep using the verification checklist in section 4 after each change.
2. Add Google OAuth credentials only when you are ready to switch `GBP_MODE` to `live`.
3. Add a Gemini key only if you want Gemini scoring, and decide whether real mention text may be sent.
4. Install Tesseract and ffmpeg on any machine that should analyse media locally.
5. Apply any new SQL files under `supabase/migrations/` before using new tables.

---

## Quick start reminder

```
# backend
cd backend
.venv\Scripts\activate
uvicorn app.main:app --port 8000

# worker (second terminal)
cd backend
.venv\Scripts\activate
python worker.py

# frontend (third terminal)
cd frontend
npm run dev
```

Then open the website, sign in, and follow section 4.
