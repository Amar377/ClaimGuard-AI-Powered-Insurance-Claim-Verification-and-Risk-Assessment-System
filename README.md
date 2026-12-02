# ClaimGuard

ClaimGuard is a FastAPI, PostgreSQL and React decision-support system for insurance claim review. AI extraction and independent verification remain advisory; consequential decisions require authorized human review.

## Local setup on Windows

Requirements: Python 3.11, Node.js 22.12+ (24 also supported), PostgreSQL 14+, and Tesseract OCR.

### 1. PostgreSQL

Install PostgreSQL for Windows and create a database:

```sql
CREATE DATABASE claimguard_db;
CREATE USER claimguard WITH PASSWORD 'choose-a-local-password';
GRANT ALL PRIVILEGES ON DATABASE claimguard_db TO claimguard;
```

Set `DATABASE_URL` in `backend\.env` using a URL-encoded password:

```text
DATABASE_URL=postgresql+psycopg://claimguard:URL_ENCODED_PASSWORD@127.0.0.1:5432/claimguard_db
FRONTEND_ORIGINS=http://localhost:5173
```

### 2. Tesseract OCR

Install Tesseract OCR for Windows, then add `C:\Program Files\Tesseract-OCR` to `PATH`. Verify:

```powershell
tesseract --version
```

### 3. Backend

```powershell
cd "<project path>\backend"
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

Backend: `http://127.0.0.1:8000`; API docs: `http://127.0.0.1:8000/docs`.

### 4. Frontend

```powershell
cd "<project path>\frontend"
npm install
Copy-Item .env.example .env
npm run dev
```

Vite normally runs at `http://localhost:5173`.

## Environment variables

Backend provider credentials and routing environment variables:

- `GROQ_API_KEY`, `GROQ_MODEL`
- `GEMINI_API_KEY`, `GEMINI_MODEL`
- `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`
- `AI_PROVIDER`, `AI_ROUTING_MODE`
- `AI_MONTHLY_BUDGET_USD`
- `AI_COST_RATES_JSON`
- `AI_MAX_OUTPUT_TOKENS`
- `AI_TIMEOUT_SECONDS`
- `AI_MAX_RETRIES`

API keys remain only in backend environment variables or backend secrets. They are never returned by the API or stored in browser storage or the database.

Supported provider models are exposed only by the backend:

- Groq: `openai/gpt-oss-120b`
- Gemini: `gemini-3.5-flash-lite`
- OpenRouter: `openai/gpt-oss-120b`

The global provider/model/routing selection is persisted in PostgreSQL through migration `20261202_07`. Only an `admin` user may change it.

### Switch provider from PowerShell

For local development (`AUTH_ENABLED=false`), choose a provider whose key is configured in `backend/.env`:

```powershell
$body = @{ provider = 'groq'; model = 'openai/gpt-oss-120b'; routing_mode = 'manual' } | ConvertTo-Json
Invoke-RestMethod -Method Put -Uri 'http://127.0.0.1:8000/api/ai/configuration' -ContentType 'application/json' -Headers @{ 'X-Actor' = 'local-admin' } -Body $body
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/ai/providers'
```

Use `routing_mode = 'automatic'` to allow fallback. In authenticated mode, first POST to `/api/auth/login` with an admin account, then send `Authorization = "Bearer $($login.access_token)"` in the configuration request headers. The selected provider/model is saved in PostgreSQL and survives backend restarts.

## Authentication

Local development may use `AUTH_ENABLED=false`. Set `AUTH_ENABLED=true`, `AUTH_TOKEN_SECRET` and `AUTH_USERS_JSON` for token-authenticated deployments. Generate a password hash and signing secret with:

```powershell
cd "<project path>\backend"
.\.venv\Scripts\Activate.ps1
python -m app.core.auth reviewer --role reviewer
python -m app.core.auth operator --role operator
python -m app.core.auth admin --role admin
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

The AI configuration endpoints require `admin` in authenticated mode. Reviewer decisions and claim deletion retain their existing role checks.

## AI routing

Manual mode uses the selected provider and model and does not silently fall back. Automatic mode uses the selected provider first, then follows Groq → Gemini → OpenRouter for providers not explicitly prioritized.

Independent verification excludes providers attempted during extraction. The Settings page's Test Connection action makes a small real provider request and uses the same budget reservation and model-run accounting rules as claim analysis.

The provider list shows whether a backend credential is configured, not whether it has been verified. Test Connection checks the selected provider and model with that credential and reports authentication, permission, model, quota, timeout, and network failures separately. Provider keys remain backend-only.

Document upload and text extraction are not AI verification. Empty documents are marked for attention, and unrelated text is marked for human review; analysis is blocked when there is no recognizable claim evidence or claimant-provided incident description. Extracted fields are accepted only when their evidence quote is present in the source and supports the field value. Conflicting or unsupported values remain unapproved for human review.

## Deployment

### Render backend

Deploy the `backend` directory as a Python web service. Set `DATABASE_URL` to the existing Render PostgreSQL connection, set `FRONTEND_ORIGINS` to the exact Vercel origin, set `AUTH_*` variables, provider keys and `AI_*` variables, and run:

```text
python -m alembic upgrade head
python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Do not replace or reset the existing Render PostgreSQL database. Render secrets must never be committed.

### Vercel frontend

Deploy the `frontend` directory. Set `VITE_API_BASE_URL` to `https://your-render-service.onrender.com/api`. Redeploy after environment changes.

Set `FRONTEND_ORIGINS` on Render to the Vercel URL, or a comma-separated list of allowed origins. Do not configure provider keys in Vercel.

## Testing

Backend:

```powershell
cd "<project path>\backend"
.\.venv\Scripts\Activate.ps1
python -m pytest -q
python -m pip check
```

Frontend:

```powershell
cd "<project path>\frontend"
npm run build
npm run test:e2e
```

External provider calls are mocked in automated tests. Live Test Connection calls require configured credentials and consume provider quota where applicable.

## Troubleshooting

- `DATABASE_URL` unavailable: confirm PostgreSQL is running and the database/user passwords are URL-encoded.
- Migration failure: run `python -m alembic upgrade head` against the existing database, not against a replacement database.
- CORS failure: set `FRONTEND_ORIGINS` on the backend to the exact frontend origin.
- OCR unavailable: verify `tesseract --version` and the Windows `PATH`.
- Provider 401/403: replace the invalid backend API key.
- Provider 404: use only a backend-supported model ID.
- Provider 429: wait and retry; provider quota/rate limits apply.
- Budget exhausted or unknown cost: reconcile unresolved model runs or configure exact provider/model rates in `AI_COST_RATES_JSON`.
