# ClaimGuard project audit

Updated 2026-11-28. This audit covers the repository available to the current workspace. The user's moved `Projects` copy was not present in the accessible filesystem, so verify that copy separately.

## Repository scope

The project uses React 18/Vite, FastAPI/Python 3.11, SQLAlchemy, PostgreSQL and OpenAI/Gemini/Groq SDKs, with optional Ollama. It contains claim CRUD, document processing, analysis, reviewer actions, evaluation recording, Docker Compose and a `docs/` folder. The inspected directory has no Git metadata.

The Phase 1 project definition is documented in [`PROJECT_DEFINITION.md`](PROJECT_DEFINITION.md), including the target users, scope, requirements, workflow and expected outcomes.

## Verified database facts

A read-only inspection confirmed tables `claims`, `claim_documents`, `audit_events` and `model_runs`; claim primary keys are integers; the amount column is physically `claims.claimed_amount`; document claim foreign keys are integers; audit/model-run claim references are strings. Alembic revisions 01–04 were applied without rewriting or deleting existing rows. Revision 04 adds a unique per-claim document fingerprint index after the database was checked for duplicates. The live API e2e check used one synthetic claim and document, then removed only those test rows/files; final counts for claims, documents, audit events and model runs were zero.

## Findings addressed in this implementation pass

- Preserved the `claim_amount` ORM/API name while explicitly mapping it to physical `claimed_amount`.
- Replaced unversioned startup DDL with an additive Alembic migration that is run before service startup.
- Added nullable claimant/policy/date/amount draft fields and removed fake `Unknown`/`PENDING` defaults.
- Converted integer claim IDs to strings for the legacy audit/model-run reference columns.
- Added date validation, role-based token auth for production configuration, reviewer/admin checks and local-only caller-controlled demo identity.
- Added upload content signatures, file size limits, multiple files, duplicate fingerprints, transaction cleanup, download, extraction states and optional OCR.
- Added claim search/filtering, status metrics, recent activity, audit/document detail, model-run monitoring and real evaluation evidence recording.
- Changed chunk processing to per-chunk calls, require evidence for accepted extracted values, avoid overwriting non-empty user values, and identify explicitly labeled cross-document claimant, policy, date and amount conflicts.
- Added model-matched provider rates from official published pricing to the backend env example and active backend env; mismatched model IDs are blocked when budget enforcement is enabled.
- Fixed Compose frontend `/api` routing, API health dependencies, and backend migration files. Built and ran all Compose services; a real upload-to-verification flow through the frontend proxy passed.
- Changed the backend container to an unprivileged UID/GID 10001 and added a Compose volume initializer; a real API upload/extraction smoke test verified mounted-volume writes under that account.
- Restricted all Compose host-port bindings to loopback so the local database and API are not exposed to other network interfaces by default.

## Remaining risks and incomplete work

- The current audit is not a security certification. No malware scanner, managed object storage, external identity provider, distributed rate limiter or secrets manager is included.
- Local mode still allows caller-selected `X-Actor`; do not expose that mode publicly.
- Simple extraction and fallback select the lowest estimated cost only when every available model has matching configured rates; task/length preference controls other routes. One live Gemini/Groq comparison is recorded, but this remains a partial selector without quality/latency scoring or context-window metadata. Provider failures are recorded by provider/model/error type; OpenAI quota fallback was observed live.
- Cost estimates use configured model-matched rates and label token usage as provider-reported or estimated. Billable attempts with unknown cost fail closed, including failed requests. A PostgreSQL advisory lock rejects overlapping budgeted analyses and was exercised across two sessions; full simultaneous API and retry/fallback spend tests remain.
- The Compose image includes native Tesseract and a synthetic PNG OCR smoke test passed; OCR quality on representative scanned documents is still unverified. One live PostgreSQL and one Compose end-to-end AI flow passed with Gemini and Groq; OpenAI calls failed because account credits were exhausted.
- Full ten-scenario CA4 evidence, broad browser responsive/error-state coverage, Nimbus deployment, and production security review remain incomplete. Docker images, a live browser happy path, and two mocked Playwright UI checks (including 375px API failure handling) are verified.
- Workspace still points to the old Downloads location, not the Projects copy named in chat.

See `IMPLEMENTATION_STATUS.md` and `EVALUATION_REPORT.md` for commands and evidence.
