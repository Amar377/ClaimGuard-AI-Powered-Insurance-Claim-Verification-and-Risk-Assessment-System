# ClaimGuard — AI Insurance Claim Verification System

ClaimGuard is an academic decision-support application built with React/Vite, FastAPI, SQLAlchemy and PostgreSQL. It accepts claim details and supporting documents, extracts evidence-backed fields with a configured model, requests independent verification from a different provider, applies deterministic policy and risk checks, and routes incomplete or disputed claims to a human reviewer. Recommendations are decision support only; claim approval or rejection always requires an authorized human reviewer.

## Requirements

- Python 3.11
- Node.js 22.12+ (Node 24 also works)
- PostgreSQL 14+ or Docker Compose
- Optional AI provider credentials: Groq, Google Gemini and OpenRouter. At least two distinct providers are needed for independent AI verification.
- OCR: Tesseract is included in the Docker Compose backend image. For a host-run backend, install the Tesseract executable on the host; Python OCR packages are included.

## Run locally on Windows

Create the backend environment and install dependencies:

```powershell
cd "<project path>\backend"
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Set `DATABASE_URL` in `backend\.env` to a PostgreSQL database you control. For the bundled local Compose database, use `postgresql+psycopg://postgres:localdevpassword@127.0.0.1:15432/claimguard_db`; Compose itself connects internally to `db:5432`. The host mapping is loopback-only and uses port `15432` to avoid colliding with a PostgreSQL service already on `5432`. Do not use the local-only password for a public deployment. Add provider keys only to this backend environment file.

Run the versioned, additive schema migration, then start FastAPI:

```powershell
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

Open a second PowerShell terminal for the frontend:

```powershell
cd "<project path>\frontend"
npm install
npm run dev
```

Open the URL Vite prints, usually `http://localhost:5173/`. FastAPI documentation is at `http://127.0.0.1:8000/docs`. Confirm `/api/health` and `/api/health/schema` before creating a claim.

### Use PostgreSQL from Docker Compose

Create `backend\.env` first, then from the project root:

```powershell
cd "<project path>"
docker compose up --build
```

Compose starts PostgreSQL, runs Alembic before the backend, health-checks the API, and serves the frontend through Nginx with `/api` proxied to FastAPI. Host ports bind to loopback only; the bundled database is mapped to host port `15432` to avoid a conflict with PostgreSQL already using `5432`. The Compose database volume persists between restarts. Back up data before removing volumes.

## Authentication and secrets

Local development has `AUTH_ENABLED=false`; `X-Actor` is only a demo identity label and does not authenticate anyone. Production mode refuses to start without configured token authentication. Generate a password hash and signing secret, then set `AUTH_ENABLED=true`, `AUTH_TOKEN_SECRET` (at least 32 characters), and `AUTH_USERS_JSON` in `backend/.env`. To generate a reviewer hash:

```powershell
cd "<project path>\backend"
.\.venv\Scripts\Activate.ps1
python -m app.core.auth reviewer --role reviewer
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Paste the generated account JSON and secret into the backend environment file. Roles are `operator`, `reviewer`, and `admin`; reviewer decisions require the reviewer role, and claim deletion requires admin. For public or regulated use, integrate an organization identity provider, use managed secrets, HTTPS, private object storage, malware scanning, distributed rate limiting and operational monitoring. The bundled account store and per-process login limiter are suitable for an academic deployment, not a production identity platform.

## AI costs and providers

Provider keys are backend-only. Extraction and verification use Groq → Gemini → OpenRouter; verification excludes every provider attempted for extraction. Each request is reserved in a persisted UTC monthly budget period and requires exact provider/model-matched rates. The budget must be positive; missing or mismatched rates block requests. OpenRouter is pinned to CoreWeave for `openai/gpt-oss-120b`; its OpenRouter catalog rate verified 2026-11-30 is $0.03/M input and $0.17/M output tokens. OpenAI is retired and is not an active provider; legacy rate entries do not enable its selection. Historical unknown costs remain visible as separate unresolved liabilities, are not carried into the new month's spend, and are never presented as zero. Unknown-cost attempts in the active month block further paid requests until separately reconciled with evidence; reconciliation does not rewrite the original model-run row. Current-month spend and remaining budget are shown as unavailable while current-month costs are unknown.

## Policy and fraud-risk decision support

The additive `20261201_06` migration adds nullable assessment JSON to claims and creates a PostgreSQL-backed policy registry with clearly labeled synthetic demo policies. Demo records are never treated as authoritative. Policy checks evaluate policy existence and dates, claimant/vehicle matches, documented perils and exclusions, deductibles, and limits. Missing or synthetic policy data requires human review. Explainable risk indicators cover possible duplicate claims, repeat policy/policyholder activity within 30 days, evidence discrepancies, reused documents, and amounts at least 90% of a known authoritative limit. Indicators prioritize review; they are not proof of fraud and do not decide claims.

The overview dashboard presents processed/pending/verified/rejected counts, a 12-month claim trend, risk distribution, provider usage/cost availability, and the synthetic policy registry. Claim details include the workflow timeline, policy check evidence and coverage breakdown, risk score with explanations, recommendation, and human-review controls. A recommendation may say `eligible_for_approval` or `recommend_rejection`, but it never changes the persisted claim decision.

## Tests and build

```powershell
cd "<project path>\backend"
.\.venv\Scripts\Activate.ps1
python -m pytest -q
python -m pip check
```

```powershell
cd "<project path>\frontend"
npm run build
```

Run the repeatable browser UI checks while the Compose app is available at `http://127.0.0.1:5173`. They exercise claim creation, drag-and-drop staging, file preview/removal, upload and analysis, plus an API error on a 375px viewport with no horizontal overflow; API responses are mocked:

```powershell
cd "<project path>\frontend"
npm run test:e2e
```

## Scope and limitations

The implementation includes claim CRUD, additive Alembic schema compatibility, multi-file upload for PDF/TXT/DOCX/PNG/JPG, duplicate detection, extraction status, optional Tesseract OCR, chunk-level extraction, evidence checks, a distinct-provider verification attempt, explicit labeled date/amount conflict checks, human-review controls, audit history, model-run metrics, token authentication and evaluation evidence recording.

No authoritative insurer policy source is integrated; the built-in policy registry contains synthetic demonstration examples only. Unsupported or missing fields are not verified. Host-run OCR requires a separate Tesseract installation; the Compose backend image includes Tesseract. Model routing is preference-based, cost is only available when current rates are configured, and live-provider behavior depends on the keys and quotas you supply. Earlier live-provider observations in the evaluation documents describe the previous configuration; the current Groq → Gemini → OpenRouter chain has only mocked verification in this change. No live fallback or OpenRouter request was made. The ten CA4 scenarios do not all have complete evidence. One live browser happy path and two mocked Playwright UI checks passed, including a narrow-screen API error state; broader browser coverage and Nimbus deployment are still pending. See `docs/EVALUATION_REPORT.md` for historical test evidence and `docs/IMPLEMENTATION_STATUS.md` for remaining work.

## Documentation

- `docs/PROJECT_AUDIT.md` — audit findings and known limitations
- `docs/PROJECT_DEFINITION.md` — project objectives, scope, users, requirements and workflow
- `docs/IMPLEMENTATION_STATUS.md` — implementation and verification evidence
- `docs/EVALUATION_REPORT.md`, `docs/EVALUATION_PLAN.md`, `docs/CA4_EVALUATION_EVIDENCE.md` — CA4 results, scenario plan and detailed evidence record
- `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md` — workflow and PostgreSQL compatibility
- `docs/DEPLOYMENT_GUIDE.md`, `docs/NIMBUS_DEPLOYMENT.md` — local, Compose and Nimbus guidance
- `docs/PHASE_ROADMAP.md`, `docs/PHASE_CHECKLIST.md`, `docs/REPORT_TEMPLATE.md` — CA4 roadmap, completion tracker and technical report
- `docs/VIVA_PREPARATION.md` — viva preparation and demo sequence
