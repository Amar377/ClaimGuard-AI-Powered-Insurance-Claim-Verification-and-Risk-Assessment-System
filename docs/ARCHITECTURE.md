# ClaimGuard architecture

```mermaid
flowchart LR
 UI[React and Vite] --> API[FastAPI REST API]
 API --> AUTH[JWT authentication and role checks]
 AUTH --> DOC[Upload validation and secure local storage]
 DOC --> EXT[PDF DOCX TXT extraction and optional OCR]
 EXT --> LLM[Provider gateway and bounded chunk extraction]
 LLM --> PYD[Pydantic and evidence validation]
 PYD --> VERIFY[Different-provider verification attempt]
 VERIFY --> RULES[Field conflicts and deterministic policy rules]
 RULES --> RISK[Explainable risk indicators]
 RISK --> DB[(PostgreSQL)]
 DB --> AUDIT[Audit events and model usage]
 AUDIT --> UI
 RULES --> HUMAN[Human review for incomplete or disputed claims]
 RISK --> HUMAN
 HUMAN --> DB
```

## Trust and security boundaries

- Provider credentials remain in the backend environment and are never included in frontend bundles.
- In production, API routes require signed bearer tokens. Users are provisioned as operator, reviewer or admin using PBKDF2 password hashes. Reviewer actions require reviewer/admin role; deletion requires admin.
- The Compose backend runs as unprivileged UID/GID 10001. A one-shot initializer assigns the named uploads volume to that account before the API starts.
- Local development defaults to authentication disabled. `X-Actor` in this mode is only a caller-controlled demo label and is not authentication.
- Uploaded text is untrusted evidence. Prompts label it as data; Pydantic validation and evidence checks run before accepting extracted values.
- User-entered non-empty claim fields are not silently replaced by model output. Conflicts, unsupported values, missing fields and unavailable verification route to information-needed or human-review states. Conflicting claims go to `under_review`, even when a disputed field is left blank.
- Approval and rejection are human actions with explicit confirmation; rejection also requires a policy basis. The internal policy registry is PostgreSQL-backed but seeded only with explicitly synthetic examples; it is not an authoritative insurer source.

## Processing and persistence

The React dashboard calls FastAPI under `/api`. FastAPI validates claims and uploads, limits size and file types, fingerprints documents, extracts PDF/DOCX/TXT text and attempts OCR for images/scanned PDFs when Tesseract is installed. The workflow sends bounded chunks to a configured provider, validates structured JSON and evidence, attempts verification through a provider not used for extraction, compares explicitly labeled dates/amounts across documents, validates policy and coverage details, computes explainable fraud-risk indicators, and persists the assessment and recommendation with claims, documents, audit events and model runs in PostgreSQL. Missing or synthetic policy data routes to human review. Risk indicators are triage signals only; neither a recommendation nor a risk score is an automated claim decision.

The policy engine checks policy existence and effective dates, claimant and vehicle matches, covered perils, exclusion mentions, deductibles and coverage limits. The risk assessor surfaces possible duplicates, repeated policyholder/policy activity within 30 days, document discrepancies/reuse and amounts at least 90% of a known authoritative limit. Claim records store nullable policy, risk and recommendation JSON; existing claims are not backfilled.

The overview dashboard consumes `/api/metrics` for claim counts/trends, provider usage/cost availability and risk distribution, and `/api/policies` for the clearly labeled demo policy list. Claim detail returns the stored assessment and recommendation fields alongside extraction, verification, issues and decision status.

The gateway uses the fixed Groq → Gemini → OpenRouter order for extraction and verification, excluding every provider attempted for extraction from independent verification. OpenAI is retired and is not an active provider. Groq and OpenRouter use OpenAI-compatible HTTP endpoints; the `openai/` prefix in a model ID does not make OpenAI the provider. Gemini retains its native client. OpenRouter is restricted to CoreWeave for `openai/gpt-oss-120b`, matching its configured $0.03/M input and $0.17/M output rates. Each request is reserved in a persisted UTC monthly budget period before sending, then finalized with provider/model, usage, configured cost estimate, status, failure reason and latency. Current-period spend is isolated from older records. Unresolved prior-period costs remain separately visible; unknown costs in the active month block new paid requests. Reconciliation is a separate, audited record and does not rewrite the original model run. It does not optimize model choice using quality or latency feedback. Earlier live-provider observations in the evaluation documents describe the previous provider configuration; the current chain has not been live-tested.

## Limits

This is an academic decision-support prototype. `X-Actor` is insecure in local mode. Environment-managed users, process-local API/login throttling and local file storage are not a production identity/storage platform. The Compose image includes Tesseract; host-run backends need a separate install. Cross-document deterministic checks cover explicitly labeled claimant names, policy numbers, dates and amounts; incident descriptions and unlabeled values rely on provider output and human review. Nimbus deployment and broad cross-browser/responsive tests are not verified. One live browser happy path and a repeatable mocked Playwright UI check passed; CA4 edge scenarios remain partial.
