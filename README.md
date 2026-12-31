# AI Internship Finder

An India-focused career discovery application for students and fresh graduates. AI Internship Finder makes the fit between a candidate's documented skills and an opportunity's stated requirements easier to understand—with visible evidence, an explainable readiness score, and practical next steps.

**There are no seeded or sample job listings.** The discovery page stays empty until an administrator adds a real opportunity from an official or authorized source, verifies it, and publishes it.

## Features

- Responsive landing page, opportunity discovery, real database-backed platform counts, light/dark themes, and accessible keyboard/focus states.
- Student registration, login/logout, signed HTTP-only session cookies, scrypt password hashes, CSRF protection, and account/data deletion.
- Student profile editing and PDF/DOCX resume text extraction (5 MB max); detected skills, education, and project evidence can be reviewed and edited.
- Canonical skill names and explainable match scores. A score combines skill coverage (50%), proficiency alignment (30%), experience (10%), and project relevance (10%). Listing order uses readiness (80%) plus a location/work-mode preference bonus (10%) and an interest overlap bonus (10%); these preference bonuses do not alter the displayed readiness score. Scores are guidance, not hiring probabilities. Recommendations require a score of at least 60 and exclude listings with a realism score below 50.
- Visible match breakdowns, missing skills, eligibility review hints, listing sources, verification dates, and application links.
- Saved/applied application tracker, status updates, and gap-based 30-day learning plan using official/free documentation links.
- Persistent career-assistant history. Guided local responses work without an external key; an OpenAI chat-completions integration is available only after the student explicitly consents to send the chat and limited profile context. The resume file, account email, and name are not sent.
- Admin listing create/edit/verify/publish/unpublish/delete, CSV import, and student account access suspension/reactivation.
- No fabricated testimonials, listings, or platform metrics.

## Architecture

```text
Browser (semantic HTML, responsive CSS, vanilla JavaScript)
           │ same-origin JSON API + signed session cookie
           ▼
FastAPI application ── SQLAlchemy ORM ── SQLite database (persistent local volume)
       ├── resume text extraction (pypdf, python-docx)
       ├── deterministic skill normalization, realism checks, and readiness scoring
       ├── persistent profiles, application tracking, and assistant chat history
       └── optional, consent-gated OpenAI chat-completions API
```

The repository started with design and requirements documents but no application code or established framework. This implementation uses FastAPI with a small, same-origin HTML/CSS/JavaScript frontend to keep deployment simple. SQLite is the default relational store and is suitable for a single application instance with persistent disk. The matching, skill extraction, and resume parsing are deterministic; they do not claim to be a trained model. The optional LLM is used only for assistant conversation when `OPENAI_API_KEY` is configured and the user checks the external-AI consent box.

## Run locally

Requirements: Python 3.12+.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set a unique `SESSION_SECRET` and, if you need the admin console, set `ADMIN_EMAIL` and a strong `ADMIN_PASSWORD` in your environment. The first startup creates that admin account if it does not already exist. To load the example file in a POSIX shell:

```bash
set -a
. ./.env
set +a
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. The OpenAPI explorer is at <http://127.0.0.1:8000/docs>. Local data is created at `data/ai_internship_finder.db` (ignored by Git). Set `DATABASE_URL` to a SQLAlchemy URL if you have also installed the matching database driver; SQLite is the database configuration exercised by this repository.

### Environment variables

| Variable | Required | Description |
| --- | --- | --- |
| `APP_ENV` | No | `development` locally; set to `production` to require a configured session secret, enable secure cookies, and send HSTS. |
| `SESSION_SECRET` | Production | Long random signing secret for the session cookie. Never commit it. |
| `DATABASE_URL` | No | SQLAlchemy connection URL; defaults to `sqlite:///./data/ai_internship_finder.db`. Persist the database directory in deployment. |
| `ADMIN_EMAIL` | For admin setup | Email for the initial administrator account. |
| `ADMIN_PASSWORD` | For admin setup | Strong initial administrator password. Configure before first startup; changing this variable later does not rotate an existing password. |
| `OPENAI_API_KEY` | No | Server-side key for optional OpenAI chat-completions. Never sent to the browser. |
| `OPENAI_MODEL` | No | Chat model name; defaults to `gpt-4o-mini`. |
| `PORT` | No | HTTP port; defaults to `8000`, including in the container. |

When a student opts into external AI, the assistant sends the current message, recent conversation, and profile context limited to education, skills, projects, certifications, experience, interests, and work preferences. It omits the student's name, email, locations, and resume file. Without the checkbox, the request uses local guided responses only.

## Listing workflow and CSV format

1. Start the service with `ADMIN_EMAIL` and `ADMIN_PASSWORD` set.
2. Sign in with that administrator account and open **Manage listings**.
3. Add a listing manually or import a CSV. Each listing must include its original application URL and source name/URL.
4. Check the role and source, then select **Verify & publish**. Changes to source or role details automatically return a listing to pending review.

Required CSV columns: `title`, `company`, `description`, `application_url`, `source_name`, `source_url`. Optional columns mirror the listing fields (`required_skills` uses `|` between skills; booleans accept `true`/`false`). Imports are always pending by default unless a trusted administrator explicitly supplies both `verified=true` and `status=published`. Invalid rows are reported with line numbers; a CSV must be UTF-8 and no larger than 2 MB.
The admin workspace includes a downloadable empty [CSV template](/static/opportunities-template.csv).

## API surface

- `GET /api/health`, `/api/stats`, `/api/opportunities` — health, actual published-listing counts, and public verified discovery.
- `POST /api/auth/register`, `/api/auth/login`, `/api/auth/logout`, `GET /api/me` — session authentication. Unsafe requests require the token returned by `GET /api/csrf` in `X-CSRF-Token`.
- `GET/PUT /api/profile`, `POST /api/resume`, `DELETE /api/account` — profile, resume analysis, and data deletion.
- `GET /api/matches`, `/api/roadmap`, `/api/applications`, `POST /api/applications` — student matching, roadmap, and tracker.
- `GET /api/assistant/history`, `POST /api/assistant` — persistent, opt-in career assistant.
- `/api/admin/opportunities`, `/api/admin/import`, `/api/admin/users` — admin-only listing and account management.

## Tests

```bash
python -m pytest -q
```

Tests use an isolated in-memory SQLite database for API requests and do not add sample listings to the application database.

## Deployment

Build the included single-container image and provide production environment variables through the deployment platform's secret/configuration manager:

```bash
docker build -t ai-internship-finder .
docker run --rm -p 8000:8000 \
  -e SESSION_SECRET='set-a-long-random-secret' \
  -e ADMIN_EMAIL='admin@example.org' \
  -e ADMIN_PASSWORD='set-a-strong-password' \
  -v ai-internship-finder-data:/app/data ai-internship-finder
```

Keep `/app/data` on a persistent volume or configure a managed relational database and install its SQLAlchemy driver. Use HTTPS at the ingress, restrict administrator credentials, back up the database, and rotate the session secret deliberately (rotation signs out existing sessions). This app intentionally has no scraping integration: import only sources you are authorized to use and re-check deadlines and application links.

### Vercel + managed PostgreSQL

The included `vercel.json` and `api/index.py` deploy FastAPI as a serverless application. Use Neon or another encrypted PostgreSQL provider:

1. Create a dedicated database role for the application, with access only to this application's database and least-privilege table privileges.
2. Add `DATABASE_URL` as a Vercel secret/environment variable. Use the provider's TLS URL (normally `postgresql+psycopg://...?...&sslmode=require`) and never expose it in frontend code or repository files.
3. Set `APP_ENV=production`, `SESSION_SECRET` to at least 32 bytes of cryptographically random data, `ADMIN_EMAIL`, and a strong `ADMIN_PASSWORD` (16+ characters).
4. Run `alembic upgrade head` against the production database before the first deployment. Do not rely on `create_all` for production schema changes.
5. Deploy with `npx vercel --prod`.

Database credentials provide direct database access only to authorized users; no database endpoint or table is exposed through the frontend/API. Restrict database console access with the provider, require MFA, rotate the database password, and avoid using a database owner role for the application. The app uses Argon2 password hashes, signed HTTP-only cookies, CSRF checks, role checks, strict session cookies in production, security headers, and input/rate limits. An in-process rate limiter is suitable only for a single instance; use Vercel/edge or a managed Redis limiter for large-scale deployments.

## Current boundaries

- Resume extraction uses text extraction plus a curated skill dictionary and simple section heuristics; it does not reliably infer names, grades, certifications, regional-language content, or unsupported skills. Review every extracted field.
- Eligibility is a review hint, not an admission decision. The score does not factor in college name, gender, age, or protected attributes.
- The built-in rate limiter is in-process; use an edge/API gateway limiter before multi-instance deployment.
- No external listings, recruiter integrations, email notifications, or user-uploaded resume files are retained. Parsed resume text stays in the student's profile until account deletion.
- The app is an MVP: SQLite schema creation is automatic for a fresh database; production schema changes should be managed with explicit database migrations.

## Source documents

- [Requirements](requirements.md)
- [System design](design.md)
