# Local and Nimbus deployment guide

## Windows local setup

From a PowerShell terminal, create and install the backend environment:

```powershell
cd "<project path>\backend"
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Configure `DATABASE_URL`, frontend origin, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, their model IDs, authentication mode and upload directory in `backend\.env`. The active order is Groq → Gemini → OpenRouter for both extraction and verification; verification skips every extraction provider. Do not overwrite an existing `.env`. The `claimed_amount` database compatibility is handled by Alembic; do not rename the physical column.

Install PostgreSQL locally and create the ClaimGuard database and user. Set `DATABASE_URL` to the existing database you control, for example `postgresql+psycopg://claimguard:URL_ENCODED_PASSWORD@127.0.0.1:5432/claimguard_db`. Do not replace or reset an existing Render or local database.

Then migrate and start the backend:

```powershell
cd "<project path>\backend"
.\.venv\Scripts\Activate.ps1
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

Start the Vite frontend in another terminal:

```powershell
cd "<project path>\frontend"
npm install
npm run dev
```

Use the URL Vite prints, usually `http://localhost:5173/`. Check `http://127.0.0.1:8000/api/health`, `/api/health/schema`, and `/docs`.

## OCR setup

PDF text extraction and DOCX/TXT extraction run in Python. Scanned PDF or image OCR needs the Tesseract executable. Install Tesseract for Windows and ensure it is discoverable on `PATH`. If unavailable, the original document is retained with `ocr_unavailable` status and analysis routes it for information/review.

## Authenticated deployment configuration

Local development may use `AUTH_ENABLED=false`; `X-Actor` in this mode is an unauthenticated demo label. Production mode refuses to start if auth is disabled. Enable auth and provision hashed users:

```powershell
cd "<project path>\backend"
.\.venv\Scripts\Activate.ps1
python -m app.core.auth reviewer --role reviewer
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set `AUTH_ENABLED=true`, `AUTH_TOKEN_SECRET` (32 or more characters), `AUTH_USERS_JSON`, and `API_RATE_LIMIT_PER_MINUTE` in `backend\.env`. The API limit defaults to 120 requests per minute per caller address as observed by the backend and returns HTTP 429 with `Retry-After` when reached. To use Nginx's `X-Real-IP`, configure `TRUSTED_PROXY_CIDRS` with the exact controlled proxy address or a CIDR used only by trusted proxies. Do not trust a shared network that also contains untrusted containers. If unset, requests through a reverse proxy share the proxy's rate-limit bucket. Add users using the JSON records printed by the helper. Keep passwords, signing secrets, and provider keys out of Git. This is environment-managed starter authentication; public/regulated use should use a managed identity provider, TLS, secret management, private storage, malware scanning, trusted-proxy-aware shared/distributed rate limits, backups and monitoring.

`AI_MONTHLY_BUDGET_USD` must be positive; budget enforcement cannot be disabled. Provide verified, exact-model input/output rates for every configured active billable provider in `AI_COST_RATES_JSON`. The OpenRouter entry is `openai/gpt-oss-120b` at $0.03/M input and $0.17/M output (verified 2026-11-30), sourced from OpenRouter's [model endpoint metadata](https://openrouter.ai/api/v1/models/openai/gpt-oss-120b/endpoints). Requests are pinned to CoreWeave so those rates apply; if the route or exact rate is unavailable, the request fails closed. Legacy OpenAI rate entries may remain for historical accounting but do not enable OpenAI requests. UTC monthly periods are persisted; the December 2026 period is seeded by migration and later months are created idempotently. Historical unresolved costs remain visible separately and are not carried into a new month's spend. Current-month unknown-cost attempts block further paid calls. Do not edit historical model-run statuses, replace unknown amounts with zero, or delete audit records. The application does not make live provider requests as part of tests.

## Docker-free local operation

Docker configuration has been removed. Run PostgreSQL and Tesseract natively on Windows, migrate the existing database, start FastAPI, and start Vite as described above.

## ByteXL Nimbus

Nimbus workspace, ports, secrets, persistent storage and PostgreSQL networking vary by account. Use `docs/NIMBUS_DEPLOYMENT.md`. Deploy only after provisioning database credentials, setting `ENVIRONMENT=production`, `AUTH_ENABLED=true`, a strong signing secret and hashed users, provider secrets/rates, CORS origins and durable private upload storage. The application was not deployed to Nimbus in this session; do not report it as deployed or verified.
