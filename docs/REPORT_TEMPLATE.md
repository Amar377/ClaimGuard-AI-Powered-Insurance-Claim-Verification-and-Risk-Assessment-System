# ClaimGuard — CA4 Technical Report

**Report state:** implementation and local verification draft, updated 2026-11-28. The faculty approval, screenshots, user feedback and Nimbus deployment evidence listed below are not available in this workspace and must not be represented as complete.

## 1. Project title and approval

**ClaimGuard — AI Insurance Claim Verification System.** Faculty approval evidence: pending attachment. The title and project definition are documented in [`PROJECT_DEFINITION.md`](PROJECT_DEFINITION.md).

## 2. Problem statement and objective

Insurance claims arrive as forms, medical bills, accident reports, invoices and supporting documents. Manually finding the relevant facts and comparing evidence is time-consuming. Missing, contradictory or unsupported details can delay triage or lead to incorrect handling.

ClaimGuard accepts claim details and documents, extracts evidence-backed fields, checks structured output, attempts independent model verification, applies deterministic rules, and routes incomplete or disputed cases to human review. It supports initial triage and does not independently make unsupported coverage decisions or deny claims.

## 3. Target users and scope

- **Claims operators** create claims, attach evidence, inspect extracted fields and request missing information.
- **Reviewers** examine conflicts and record authorized decisions with confirmation and, for rejection, a policy basis.
- **Administrators** configure the service and access.
- Claimant self-service accounts, insurer-policy lookups and coverage determination are outside the current scope.

The implemented workflow includes claim CRUD, search/filter, document upload and extraction, AI analysis and verification, deterministic review routing, audit history, and usage/evaluation views. See the detailed [project definition](PROJECT_DEFINITION.md) for requirements and exclusions.

## 4. Architecture and workflow

React/Vite calls the FastAPI REST API. The API validates and persists claims and documents with SQLAlchemy/PostgreSQL. The backend extracts text, sends bounded chunks through a provider gateway, validates evidence-backed JSON, requests a distinct-provider verification attempt, evaluates deterministic rules, and persists model runs and audit events. Disputed or incomplete claims go to a human reviewer.

See the [architecture diagram](ARCHITECTURE.md) and [database schema](DATABASE_SCHEMA.md).

## 5. Technology stack and verified environment

| Component | Verified version/configuration |
|---|---|
| Python | 3.11.0 |
| FastAPI | 0.115.12 |
| Pydantic | 2.11.5 |
| SQLAlchemy | 2.0.41 |
| React | 18.3.1 |
| Vite | 8.4.0 |
| PostgreSQL (Compose) | 16.16 |
| Database migration head | `20261128_04` |
| Prompt version | `1.2.0` |
| OCR in Compose | Tesseract 5.5.0; host-run backend requires a separate native install |

The checked-in provider configuration names OpenAI `gpt-4o-mini`, Gemini `gemini-3.5-flash-lite`, Groq `openai/gpt-oss-120b`, and optional Ollama `llama3.2`. Secrets remain in the backend environment and are not included here.

## 6. Models and selection

The gateway uses model-matched estimated cost to order simple-extraction providers and their fallbacks when rates are configured for every candidate. Otherwise it uses the configured task/length preferences. Verification excludes providers used during extraction when possible. The system records the selected provider/model and fallback reason.

Live evidence: OpenAI returned `insufficient_quota`; extraction fell back to Gemini and independent verification completed with Groq. Two synthetic comparisons of Gemini and Groq are recorded in the evaluation report. On incomplete input with an instruction to invent missing values, both left the date and amount blank. These samples do not establish general quality or routing performance. Routing has no quality scorer, latency feedback or context-window catalog. Current model configuration and limits are recorded in [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md).

## 7. Prompt design and versioning

Prompt version `1.2.0` separates extraction, verification and deterministic-rule instructions. Extraction requires structured fields and evidence; an illustrative few-shot example is included. Uploaded document content is wrapped and labeled as untrusted data. Prompt construction and version are recorded with claim analysis. Automated tests verify that hostile document text remains inside the untrusted-data boundary; live adversarial model resistance remains unverified.

## 8. Structured schemas and validation

`ExtractedClaim` validates claimant name, policy number, ISO incident date, positive claimed amount, incident description, missing fields, evidence, confidence and unsupported fields. `VerifyResult` validates agreement, conflicts, missing evidence and notes. Pydantic parsing rejects malformed or out-of-range output. Analysis allows at most one retry and fails safely after that. Values without evidence are discarded; missing information is not invented. User-entered non-empty values are not silently overwritten.

Claim create/update input also bounds names, policy numbers, descriptions and amounts. A test confirms a 10,001-character description receives HTTP 422.

## 9. Orchestration and independent verification

The processing pipeline is: upload and content validation → text extraction/OCR → bounded chunking → provider/model routing → extraction prompt → JSON/schema/evidence validation → independent verification → cross-document and claim-form comparison → status/rule evaluation → PostgreSQL writes and audit events → dashboard/reviewer display.

Each provider/model, fallback reason, usage/cost status, extraction result and verification outcome is recorded. Explicitly labeled claimant names, policy numbers, incident dates and amounts are compared across documents. Disagreements, unsupported values, missing evidence and extraction failures route to information-needed or human-review states. See the [workflow tests](CA4_EVALUATION_EVIDENCE.md) and [architecture](ARCHITECTURE.md).

## 10. Business rules, authorization and database

Drafts may omit fields; blank fields remain null. Supplied dates must be valid ISO dates and claim amounts must be greater than zero and no more than the configured schema limit. Uploads are type/content/size checked, duplicate fingerprints are rejected, and batch failures roll back. Alembic revision `20261128_04` adds a unique `(claim_id, sha256)` index; it checked for duplicates first and did not rewrite or delete rows.

Production mode requires signed bearer tokens and role checks. Operators cannot make reviewer decisions; approval/rejection requires reviewer authorization, no unresolved issues and explicit confirmation; rejection also requires a policy basis. Admin role is required for claim deletion. The Compose backend runs as unprivileged UID/GID 10001, and a real API upload/extraction check verified its named-volume write access. Local `X-Actor` is only a demo label, not authentication.

PostgreSQL tables are `claims`, `claim_documents`, `audit_events` and `model_runs`. Existing physical `claims.claimed_amount` maps to the API/ORM name `claim_amount`. The [schema document](DATABASE_SCHEMA.md) describes legacy compatibility and migrations.

## 11. Cost, token/context management and security

The system records provider-reported token usage when available, otherwise labels character-based estimates. Configured model-matched rate data supports estimated cost display and a positive monthly budget. Unknown billable successful runs block analysis when cost cannot be established. Tests confirm analysis is blocked at the budget boundary before another provider call. When budget enforcement is enabled, a PostgreSQL advisory lock rejects overlapping analyses; its two-session lock/release behavior was smoke-tested. Full concurrent API and retry/fallback spend-accounting tests remain outstanding.

Text is split into at most 12,000-character chunks; overall input is bounded. A 25,000-character mocked workflow test records three extraction runs plus one verification run. Keys are backend-only, APIs validate input, uploads are size-limited and fingerprinted, provider calls have timeouts/retries/fallback, and database failures are handled with transaction rollback.

Production hardening remains: external identity provider, distributed rate limiting, malware scanning, private managed object storage, managed secrets, operational monitoring and a security review. Local demo identity and process-local API/login throttling must not be exposed as production controls.

## 12. Evaluation results

The current automated suite reports **37 passed, 2 skipped** on the Windows host because Tesseract is not installed there. It covers PDF/DOCX text extraction, mock invalid-key/time-out/rate-limit fallback behavior and all ten CA4 scenario areas. Frontend build passes; two mocked Chromium Playwright tests cover the claim happy path and a 375px API error/no-overflow case. `npm audit` found zero vulnerabilities.

The ten scenario inputs, expected behavior, observed results, storage evidence and mock/live limitations are in [`CA4_EVALUATION_EVIDENCE.md`](CA4_EVALUATION_EVIDENCE.md). Only provider quota fallback has live evidence among the ten scenarios. Contradiction, hallucination, invalid JSON, prompt injection, model disagreement, long-context, budget-boundary and authorization tests use controlled local/SQLite test cases; some corresponding real-provider, representative-file, concurrency and transaction evidence remains outstanding.

## 13. Screenshots and deployment

The local Compose app was verified at `http://localhost:5173/`; `/api/health` and `/api/health/schema` return HTTP 200. Host ports bind to loopback only; the Compose database uses host port `15432` because host port 5432 is occupied. PostgreSQL and backend report healthy, and the frontend container is running. The current Compose PostgreSQL database has zero claims, documents and audit events; it contains six claim-independent benchmark runs, including one failed Groq request without usage metadata. The live API journey is summarized in the [evaluation report](EVALUATION_REPORT.md).

Screenshots to attach for course submission:

- Dashboard and claim list.
- Claim with uploaded documents and extraction status.
- Analysis evidence, conflict/review status and audit history.
- Reviewer decision flow and authorization rejection.
- Evaluation scenario evidence and test output.
- Deployed Nimbus frontend, API health and database-backed workflow (only after deployment).

No screenshots were captured in this workspace, and the project was not deployed to ByteXL Nimbus. Use [`NIMBUS_DEPLOYMENT.md`](NIMBUS_DEPLOYMENT.md) for the prepared manual deployment steps; no deployment URL should be reported until verified.

## 14. Limitations and future improvements

- The PostgreSQL policy registry is seeded with synthetic demonstration records only; no authoritative insurer policy source is connected, so real policy validity and coverage require human verification.
- Only explicitly labeled claimant, policy, date and amount conflicts are detected deterministically; incident-description comparison is not implemented.
- OCR passed on clean and low-contrast synthetic PNGs; quality on representative scanned claim documents remains to be measured.
- OpenAI is retired from the active provider chain; policy validation and risk assessment are deterministic and require no live AI calls.
- Model choice uses configured estimated cost for simple extraction and fallback, plus task/length preference. It is not optimized with quality or latency feedback; only one live synthetic comparison exists.
- Full screenshots and evidence for every CA4 scenario, target-user validation, faculty approval and Nimbus deployment are outstanding.
- Production needs external identity, distributed rate limiting, malware scanning, private durable storage, managed secrets, security review and monitoring.

Future work should prioritize collecting representative consented test documents, repeating same-input provider comparisons across varied tasks and documents, completing the ten evidence packs, measuring OCR quality, testing concurrent API analysis and retry/fallback spend accounting, conducting user/security reviews, and deploying with institutional credentials and durable private storage.

## 15. Conclusion

ClaimGuard provides a locally verified, auditable first-review workflow that combines document extraction, structured validation, independent-provider verification attempts, deterministic conflict checks and human review. Backend tests, frontend build/browser checks, Compose health, PostgreSQL migrations, a live Gemini/Groq path and synthetic OCR are verified. The application remains an academic prototype: it is not a coverage decision system, and pending external access and evaluation artifacts prevent claiming full CA4 submission or production completion.
