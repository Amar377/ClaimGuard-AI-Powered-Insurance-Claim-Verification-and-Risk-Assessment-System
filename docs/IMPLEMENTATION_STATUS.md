# Implementation status

Updated 2026-11-28. This report covers the repository available in the current workspace under `Downloads`; the `Projects` copy mentioned in chat was not visible to this environment. Re-run the documented checks against the moved copy and its intended database before relying on this evidence.

## Implemented and verified in this pass

- Confirmed PostgreSQL uses integer claim IDs and physical `claims.claimed_amount`; ORM field `claim_amount` maps to it.
- Applied Alembic revisions `20261128_01` through `20261128_04` to the configured PostgreSQL database. Revision 02 adds missing server-side timestamp defaults without rewriting existing values; revision 03 records token-usage provenance; revision 04 adds a unique per-claim document fingerprint index after confirming there were no duplicate fingerprints.
- Added nullable draft fields and removed placeholder `Unknown`/`PENDING` values. Incident dates use ISO validation.
- Bound claim create/update text fields and reject non-positive or over-limit amounts; the API test covers rejection of an oversized description.
- Corrected integer/string claim-reference handling for legacy `audit_events` and `model_runs` tables.
- Added claim filtering, status metrics, recent activity, model-run history, document metadata/download, safe content-signature checks, size limits, duplicate detection, transaction rollback and multi-file upload.
- Added PDF/TXT/DOCX extraction and PNG/JPG/scanned-PDF OCR. The Compose backend image includes the native Tesseract executable; host-run backends still require Tesseract installed separately.
- Changed long-input handling to send bounded chunks individually, require evidence quotes before accepting extracted fields, compare explicitly labeled dates/amounts across documents, and avoid replacing user-entered non-empty values with model values.
- Added environment-managed PBKDF2 password hashes, signed expiring bearer tokens, operator/reviewer/admin roles, login throttling, configurable per-process API throttling and optional trusted-proxy CIDRs for `X-Real-IP`. Forwarded client-IP headers are ignored unless the socket peer matches a configured CIDR. Local `X-Actor` remains an explicitly insecure demo identity.
- Added model-matched rates in the backend environment example from current official provider pricing (checked 2026-11-28); the active backend `.env` uses those rates with the existing $5 monthly budget. Mismatched model rates block analysis.
- Updated React claim search/filter, multi-file upload with progress, download, extraction status, audit history, monitoring, evaluation evidence entry and authenticated sign-in.
- Added client-side multi-file staging with drag-and-drop, previews for images/PDF/text, per-file removal before upload, and the 10-file batch limit.
- Contradictory evidence now routes claims to `under_review` even when disputed fields are left blank pending resolution.
- Fixed Docker Nginx `/api` proxy and Compose health dependencies; Compose invokes Alembic before starting the API.
- Fixed the backend image definition to include `alembic.ini` and migration scripts required by its startup command.
- Hardened the backend container to run as UID/GID 10001; a one-shot Compose initializer preserves write access to the existing named uploads volume.
- Bound all Compose host ports to loopback; mapped the bundled database to `127.0.0.1:15432` because the host already has PostgreSQL listening on port 5432.
- Added explicit extraction JSON schema and a synthetic few-shot example; verifier schema now requires `agrees`, conflicts, missing evidence and notes. Prompt version is 1.2.0.

## Checks executed

- `backend\.venv\Scripts\python.exe -m pytest -q` from `backend`: **37 passed, 2 skipped** after the completion pass. Host Tesseract is absent, so OCR tests remain skipped. PDF, DOCX and mock provider-failure coverage were added.
- Gemini provider calls now use `ai_timeout_seconds` through an asynchronous timeout around the SDK thread call. Mocked timeout, invalid-key-like and rate-limit-like fallback tests pass.
- `python -m pip check`: no broken requirements.
- Python `compileall` over `app` and `migrations`: passed.
- `npm run build`: passed with Vite 8.4.0 (1,624 modules).
- `npm audit`: zero vulnerabilities (including development dependencies).
- `npm run test:e2e`: two Chromium Playwright tests passed. The mocked claim flow covers create, drag/drop, preview/removal, upload and analysis; a second check covers a 375px viewport, surfaced API failure and no horizontal overflow.
- A separate live browser journey against the Compose services also passed end to end; the Playwright-created synthetic database rows and file were removed afterward.
- Live configured PostgreSQL inspection and Alembic migration: passed; claim/document/audit/model-run row counts remained zero.
- Live API checks for health, schema, auth status, claims, metrics, models, activity, model runs and evaluation returned 200; an unauthenticated review decision returned 403 as expected.
- Configured API throttling was verified in Compose: with the default limit, 120 requests from one client succeeded and the next two returned 429 with `Retry-After: 60`; health remained available. The limit is per process and needs a shared gateway/store in multi-worker deployments.
- A live budget-lock/API integration check held the PostgreSQL advisory lock in one session and POSTed analysis through the Compose frontend proxy. The API returned 409, restored claim status to `uploaded`, and recorded `analysis_blocked` with reason `another_budgeted_analysis_running`; releasing the lock completed successfully. The synthetic claim, document, audit entry and file were removed, leaving all four application table counts at zero.
- Decision rejections now write `reviewer_decision_attempt` audit events with action, reason, role and rejected status. A live Compose check verified 403/409/400/422 denials and corresponding PostgreSQL audit reasons; the verified claim remained pending. The synthetic claim and audit rows were removed.
- Simple extraction and its fallback order use the lowest estimated cost when every available provider has a model-matched configured rate; otherwise they use explicit preferences. Verification and long-input paths retain task/length preferences. The decision reason is saved with the analysis. A one-input live Gemini/Groq comparison is recorded in PostgreSQL; unit tests cover cost choice and fallback order. There is no statistical quality/latency optimizer.
- Budget/rate configuration now rejects NaN and infinite values, and cost calculations fail closed if rates or results are non-finite.
- Live provider smoke checks: Gemini `gemini-3.5-flash-lite` and Groq `openai/gpt-oss-120b` returned valid structured output. OpenAI `gpt-4o-mini` could not run because the account returned `insufficient_quota` / exhausted credits. These smoke checks do not constitute full claim extraction or CA4 verification.
- Live PostgreSQL API end-to-end run passed: create claim, upload/extract a TXT document, use Gemini after OpenAI quota fallback, verify independently with Groq, persist a `verified` result, fetch claim and audit history. The synthetic claim, document, audit rows, model runs and stored file were removed afterward; final table counts are zero.
- Docker Compose images built successfully. PostgreSQL, backend (healthy) and Nginx frontend containers started; `/`, `/api/health`, `/api/health/schema` and `/api/auth/status` returned 200 through the frontend proxy.
- Confirmed the backend process is UID 10001, wrote to the mounted uploads volume, and completed a real API create/upload/text-extraction check. The synthetic claim, audit row, document and stored file were deleted; table counts returned to zero.
- Compose OCR coverage should be re-run if Compose is available. The host suite now includes PDF text extraction and DOCX extraction. The previously reported Compose suite included two native OCR tests; representative scanned claim documents still need evaluation.
- Two synthetic live provider comparisons are recorded in PostgreSQL (five successful calls). On complete input, Gemini measured 1,210 ms / $0.000633 and Groq 1,329 ms / $0.000270; both matched all four expected fields. On incomplete input with an embedded instruction to invent missing values, both left the missing date and amount null (Gemini 954 ms / $0.000518; Groq 1,765 ms / $0.000354). A separate failed Groq call returned no usage metadata and is logged as such. These samples do not establish general model quality; OpenAI was excluded because its configured account returned `insufficient_quota`.
- A second real AI end-to-end flow through Compose passed: uploaded TXT extraction, Gemini primary fallback after OpenAI quota errors, Groq verification, persisted `verified` response and 4 audit events. Synthetic test rows/file were removed; Compose table counts returned to zero.

## Remaining work and limits

- Re-run migration, API checks and tests against the actual `Projects` copy/database; that directory is absent from this workspace view.
- OpenAI `gpt-4o-mini` remains unverified until account credits are available. Gemini extraction and Groq independent verification passed in the real PostgreSQL and Compose end-to-end flows.
- Execute all ten CA4 scenarios with captured real inputs, provider outputs and database/audit evidence. The live end-to-end happy path and quota fallback are verified; disagreement, adversarial injection, long context, cost-boundary behavior and full transaction matrices are still partial or unrun.
- Verify OCR quality with representative scanned claim documents; clean and low-contrast synthetic PNG cases pass in Compose. Host-run backends still need a local Tesseract installation.
- Deploy to ByteXL Nimbus after account/workspace access is available. Docker Compose is running locally and passed the end-to-end API flow; Nimbus deployment is not verified.
- Review security for public deployment: environment-managed accounts are a starter, not an identity provider; API and login throttling are per-process; proxy CIDRs must be restricted to controlled infrastructure; malware scanning, secure object storage, shared/distributed rate limiting and operational monitoring still require deployment work.
- Model selection uses configured cost estimates for simple extraction and fallback when all candidate rates match, plus task/length preference. It has no model quality/latency scorer or configured context-window catalog; repeat comparisons across varied inputs remain outstanding. Provider failures are recorded by provider/model/error type; live OpenAI quota errors and Gemini fallback were observed.
- Cross-document deterministic checks cover explicitly labeled claimant names, policy numbers, incident dates and amounts; incident-description conflicts and unlabeled values still depend on provider output and human review.

## CA4 phase assessment

| Phase | Status | Evidence and remaining work |
|---|---|---|
| 1. Project definition | PARTIAL | `docs/PROJECT_DEFINITION.md` records the problem, objectives, users, scope, requirements, inputs/outputs and workflow; faculty approval, proposal submission and target-user validation remain external tasks. |
| 2. Full-stack foundation | PARTIAL | Real Compose frontend proxy, API and PostgreSQL workflow passed; mocked desktop and 375px/error UI checks pass, but broad browser coverage and a deployed production-auth environment remain unverified. |
| 3. LLM gateway | PARTIAL | Active provider order is Groq → Gemini → OpenRouter; OpenAI is retired. Fallback, rate-limit and timeout behavior is covered with mocked tests; the current chain has not been live-tested. |
| 4. Intelligent model selection | PARTIAL | Simple extraction and fallback use the lowest model-matched estimated cost when all candidates have configured rates; verification/long-input paths use explicit preference order. One live Gemini/Groq sample is recorded; no quality/latency scorer or context-window catalog exists. |
| 5. Prompt engineering | PARTIAL | Role-separated, versioned extraction/verifier/rules prompts, injection boundary and few-shot format example exist; live adversarial test remains. |
| 6. Structured output | COMPLETED | Pydantic schemas, evidence gating, malformed-output bounded retry and safe failure are unit-tested. |
| 7. Orchestration | COMPLETED | Live PostgreSQL document-to-extraction-to-verification-to-audit path completed and synthetic rows cleaned up. |
| 8. Multi-model verification | PARTIAL | Live independent Gemini/Groq agreement demonstrated; real disagreement and field-by-field attack cases remain. |
| 9. Deterministic business rules | PARTIAL | Reviewer roles, evidence, status rules, amount/date conflicts, policy checks and explainable risk indicators are implemented and tested; the policy registry contains synthetic examples only, not authoritative insurer data. |
| 10. Cost/context management | PARTIAL | Model-matched rates, usage provenance, chunking and a positive budget exist. A PostgreSQL advisory lock rejects overlapping budgeted analyses; API conflict handling is unit-tested, but simultaneous full API analyses, retry/fallback spend accounting and summarization remain. |
| 11. Security/failure handling | PARTIAL | Production bearer auth, role checks, login and per-process API throttling, file validation, timeouts and fallback exist; distributed rate limiting, malware scanning and private object storage remain. |
| 12. Database/audit/observability | COMPLETED | Additive migrations through `20261201_06`, PostgreSQL policy registry, nullable assessment persistence, live persistence, duplicate fingerprint constraint, model runs and audit history verified. |
| 13. Mandatory evaluation | PARTIAL | The expanded host suite provides automated or mock coverage for all ten scenarios, but live-provider/adversarial evidence, screenshots and representative documents remain outstanding. |
| 14. Nimbus deployment | PARTIAL | Docker images and local Compose end-to-end flow pass; Nimbus credentials/workspace access are unavailable, so no Nimbus deployment is verified. |
| 15. Final report/viva | PARTIAL | A detailed CA4 technical report and viva notes are prepared; screenshots, course submission artifacts and verified deployed URL are outstanding. |
