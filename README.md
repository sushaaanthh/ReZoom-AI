# ReZoom AI

**Build better resumes. Find better opportunities.**

ReZoom AI is an AI-assisted resume workspace for creating, improving, and tailoring resumes to specific roles. It combines a structured resume editor, reusable templates, resume import, AI writing suggestions, ATS-style analysis, job-description matching, and version history.

- **Live application:** https://re-zoom-ai.vercel.app

---

## Features

### Resume builder
- Create and edit resumes with structured sections for profile details, experience, education, projects, skills, certifications, achievements, languages, and custom content.
- Preview changes while editing.
- Choose from six resume template styles: Classic, Modern, Minimal, Executive, Technical, and Creative.
- Save resumes and maintain version snapshots.

### AI resume assistance
- Import an existing PDF resume and extract its content into editable sections.
- Improve summaries and experience bullet points with AI-powered writing suggestions.
- Review suggestions and decide which changes to accept.
- Keep candidate-provided facts intact: the AI instructions explicitly prohibit inventing employers, credentials, tools, dates, or metrics.

### ATS and job-description matching
- Review an estimated ATS compatibility score and resume quality feedback.
- Compare a resume with a target job description.
- Identify relevant keywords, covered requirements, and potential skill gaps.
- Receive focused suggestions for improving role alignment.

> Scores are estimates based on the application's analysis logic. They do not represent an employer's actual ATS result or guarantee an interview.

### Account and exports
- Register, sign in, or start a guest workspace.
- Manage profile details and preferences.
- Save a resume as PDF using your browser's Print dialog (choose **Save as PDF**). DOCX export is not currently available.
- View saved resume versions, activity, and notifications.
- Export account data and manage password-reset flows (email delivery requires SMTP configuration).

---

## Technology

| Area | Technologies |
| --- | --- |
| Frontend | HTML, CSS, JavaScript, Vite |
| Backend | Python 3.11, Flask, Gunicorn |
| AI | Groq API (configurable Groq chat model) |
| PDF parsing | PyPDF2 |
| Document output | Browser print-to-PDF; no server-side DOCX export |
| Deployment | Vercel (Flask application and frontend) |

The Flask application is deployed on Vercel. It uses Supabase PostgreSQL through `DATABASE_URL`. The production connection should use the Supabase Transaction Pooler URI (port 6543) with SSL enabled.

---

## Project structure

```text
ReZoom-AI/
├── backend/
│   ├── app.py                 # Flask API and application routes
│   ├── auth.py                # Authentication and account endpoints
│   ├── config.py              # Environment and application configuration
│   ├── db.py                  # Database schema and persistence helpers
│   ├── rate_limiter.py        # API rate limiting
│   ├── services/
│   │   ├── ai_client.py       # Groq client and AI health checks
│   │   ├── matcher.py         # ATS and job-description analysis
│   │   ├── optimizer.py       # AI resume writing assistance
│   │   └── parser.py          # PDF parsing and resume normalization
│   ├── templates/             # Document templates
│   ├── requirements.txt
│   └── Dockerfile
└── frontend/
    ├── index.html             # Landing page
    ├── dashboard.html         # Resume workspace
    ├── css/                   # Stylesheets
    ├── js/                    # Frontend modules and API client
    └── package.json
```

---

## Run locally

### Prerequisites

- Python 3.11+
- Node.js and npm
- A Groq API key for AI-powered features

### 1. Clone the repository

```bash
git clone https://github.com/sushaaanthh/ReZoom-AI.git
cd ReZoom-AI
```

### 2. Configure the backend

```bash
cd backend
python -m venv .venv
```

Activate the environment:

**Windows PowerShell**
```powershell
.venv\\Scripts\\Activate.ps1
```

**macOS / Linux**
```bash
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Create `backend/.env`:

```env
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b
SECRET_KEY=replace_with_a_long_random_secret
CORS_ORIGINS=http://localhost:5173
```

Start the API:

```bash
python -m pip install gunicorn
gunicorn --bind 127.0.0.1:5000 app:app
```

The backend initializes the required PostgreSQL tables and indexes in Supabase when the application starts. Set `DATABASE_URL` in Vercel to the Supabase Transaction Pooler connection string (port 6543). Keep this secret on the backend only.

### 3. Start the frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite (usually http://localhost:5173).

The frontend API client uses the Vite development proxy/local backend configuration. For a separately hosted frontend, set `VITE_API_BASE` to the backend base URL at build time, or configure the API base using the application's supported deployment setup.

---

## Environment variables

| Variable | Required | Description |
| --- | --- | --- |
| `GROQ_API_KEY` | For AI features | API key used by the backend to call Groq. |
| `GROQ_MODEL` | No | Chat model ID. Defaults to `openai/gpt-oss-120b`. |
| `SECRET_KEY` | Required in production | Stable random secret (at least 32 characters) used to sign authentication sessions. |
| `CORS_ORIGINS` | No | Comma-separated exact allowed frontend origins; defaults to the production app origin on Vercel and localhost during development. Wildcards are ignored. |
| `GROQ_TIMEOUT_SECONDS` | No | AI request timeout; defaults to 30 seconds. |
| `MAX_UPLOAD_BYTES` | No | Maximum request/upload size; defaults to 5 MB. |
| `TOKEN_TTL_SECONDS` | No | Authentication session lifetime; defaults to 24 hours. |
| `SMTP_HOST`, `SMTP_PORT` | For email | SMTP server settings for password-reset email delivery. |
| `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` | For email | SMTP credentials and sender address. |
| `APP_PUBLIC_URL` | For email | Public application URL used to build password-reset links. |
| `VITE_API_BASE` | Deployment-specific | Optional backend base URL embedded into the frontend build. |\n| `DATABASE_URL` | Required in production | Supabase PostgreSQL transaction-pooler connection used for application data, revocable sessions, and shared rate-limit counters. Keep it server-side. |

Never commit `.env` files, API keys, database passwords, or production secrets.

---

## Frontend routes\n\n- `/` — public landing page\n- `/signin`, `/register`, `/forgot-password` — authentication screens\n- `/dashboard` — workspace entry\n- `/app/overview`, `/app/resumes`, `/app/builder`, `/app/optimizer`, `/app/matcher`, `/app/settings` — bookmarkable workspace sections\n\nLegacy `dashboard.html?auth=...` and `dashboard.html?tab=...` links remain supported.\n\n## API overview

The Flask backend exposes JSON endpoints for:

- **Health:** `GET /api/health`, `GET /api/health/ai`
- **Authentication:** `POST /api/auth/register`, `/api/auth/login`, `/api/auth/guest`, `/api/auth/logout`, `GET /api/auth/me`
- **Password recovery:** `POST /api/auth/forgot-password`, `POST /api/auth/reset-password`
- **Resumes:** `GET/POST /api/resumes`, `GET/PUT/DELETE /api/resumes/{id}`
- **Account:** profile, password, preferences, data export, and account deletion endpoints under `/api/account`
- **AI and analysis:** resume parsing, optimization, writing assistance, and job-description matching endpoints exposed by the Flask application.

For the exact request and response shapes, refer to the route handlers in `backend/app.py` and `backend/auth.py`.

---

## Deployment

The current production application is deployed on Vercel with the Flask framework integration. Keep the Flask API and frontend on this existing Vercel deployment; a separate Render backend is not required for the current setup.

### Shared API rate limiting

The API rate limiter stores atomic fixed-window counters in the existing Supabase PostgreSQL database. This keeps IP, account, authenticated-user, and daily AI quotas consistent across Vercel serverless instances without requiring a separate Redis service.

Production uses the existing server-side `DATABASE_URL` connection (Supabase transaction pooler). No additional rate-limit environment variables or API keys are required. Local development without `DATABASE_URL` uses an in-process fallback; if the configured database is unavailable, protected requests fail closed with HTTP `503` rather than silently weakening protection.

The limiter applies IP and authenticated-user limits, account-identifier limits to selected authentication routes, and shared daily AI quotas at both IP and account level so creating another account does not reset the network quota. Authentication uses HttpOnly cookies backed by revocable database sessions; password reset revokes existing sessions. A rejected request receives HTTP `429` and a `Retry-After` header.

The `rate_limit_buckets` and `auth_sessions` tables are private to the backend database connection and have row-level security enabled. Expired rate-limit counters, sessions, and reset records are opportunistically cleaned up. The application does not configure Supabase's plan-level backups: verify that automated backups/PITR are enabled for the project and periodically test a restore.
---

## Public beta

ReZoom AI is free to try during this public beta. AI features are rate-limited to protect shared capacity; repeated requests may return HTTP `429` with a retry delay. There is no paid plan or unlimited-use promise. Please report bugs and share feedback through [GitHub Issues](https://github.com/sushaaanthh/ReZoom-AI/issues).

The landing-page preview uses fictional demonstration content so visitors can explore template styles before creating an account. Replace it with your own details before exporting.

## Responsible use

- Review AI-generated edits before using them in an application.
- Confirm all dates, qualifications, skills, and achievements are accurate.
- Treat ATS and job-match scores as guidance, not hiring predictions.
- Do not upload resumes or personal information unless you are comfortable processing them through the configured services.

---

## License

No license file is currently included in this repository. Unless a license is added, the source remains subject to the repository owner's copyright and should not be assumed to be open for reuse.
