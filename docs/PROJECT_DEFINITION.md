# ClaimGuard project definition

## Project title

**ClaimGuard — AI Insurance Claim Verification System**

## Problem statement

Insurance claims arrive as a mix of forms, bills, invoices, accident reports and other supporting documents. Manually locating key facts and checking them across documents takes time. Incomplete, conflicting or unsupported information can be missed during initial review.

ClaimGuard supports the first review stage by extracting claim facts with evidence, checking the results with a separate model and deterministic rules, and directing incomplete or disputed cases to a person. It is a decision-support tool; it does not make unsupported coverage decisions or autonomously deny claims.

## Objective

Provide a full-stack application that accepts claim details and documents, stores them in PostgreSQL, extracts and validates structured information, records independent verification and rule outcomes, and gives operators and reviewers a traceable dashboard for follow-up.

## Target users

- **Claims operator:** creates a claim, attaches evidence, reviews extraction results and requests missing information.
- **Claims reviewer:** examines conflicts and evidence, records a decision with a stated basis, and uses authorized review controls.
- **Project administrator:** manages the local or deployed service configuration and administrative access.
- **Claimant:** supplies claim details and supporting documents through an operator-assisted workflow; direct claimant accounts are outside the current implementation scope.

## Scope

### Included

- Claim creation, listing, search, filtering and updates.
- PDF, DOCX, TXT, PNG and JPG/JPEG document upload, metadata storage and supported text extraction; Tesseract OCR is included in the Compose image and requires a separate install for host runs.
- Evidence-backed extraction, Pydantic validation, bounded retry, independent-provider verification and deterministic checks for supported conflicts.
- Human review controls, audit events, model-run usage/cost records and an evaluation evidence interface.
- React/Vite frontend, FastAPI REST API, SQLAlchemy persistence, PostgreSQL and Docker Compose deployment for local use.

### Excluded or not yet available

- External insurer or policy databases, so policy validity and coverage cannot be confirmed.
- Autonomous approval or rejection, claimant self-service accounts, and production identity-provider integration.
- Production Nimbus deployment, malware scanning, managed private object storage and distributed rate limiting.
- Optimized model selection based on measured quality, latency and cost; current routing uses configured provider preference and fallback.

## Functional requirements

1. Create and maintain claims while allowing drafts with missing information.
2. Validate supplied dates, text lengths and positive claim amounts; preserve unknown values as missing rather than inventing them.
3. Upload multiple supported documents with file limits, content checks, duplicate detection and claim association.
4. Extract available document text and report unsupported or failed extraction clearly.
5. Extract structured claim fields with evidence and validate them before use.
6. Request independent verification from a distinct provider when available and record disagreement or missing evidence.
7. Apply deterministic duplicate, required-field, evidence, conflict and authorization rules.
8. Route incomplete, disputed or high-impact cases to human review; record reviewer actions and audit history.
9. Persist claims, documents, extraction/verification data, model runs and audit events in PostgreSQL.
10. Display claims, documents, statuses, analysis, review history and usage/evaluation information in the dashboard.

## Non-functional requirements

- **Safety:** AI output is advisory; unsupported data is not treated as verified and disputed cases require a person.
- **Security:** provider credentials remain backend-side; production mode requires bearer-token authentication and role checks; uploads are size- and content-validated.
- **Reliability:** use versioned additive migrations, bounded provider retries, explicit failure states and transaction cleanup.
- **Traceability:** store model/provider, usage provenance, costs where estimable, status changes and audit events.
- **Maintainability:** separate frontend, API, schemas, persistence, services and migrations; keep run and deployment steps documented.
- **Performance:** bound upload and model context sizes, process long text in chunks and expose request progress/status.
- **Portability:** support Windows development and Docker Compose local deployment; Nimbus instructions are prepared but deployment is not verified.

## Inputs and outputs

| Inputs | Outputs |
|---|---|
| Claimant name, policy number, incident date, claimed amount and incident description | Validated claim fields and preserved missing values |
| PDF, DOCX, TXT, PNG or JPG/JPEG evidence | Document metadata, extracted text and extraction status |
| Configured backend provider credentials and budget settings | Extraction, independent verification, provider usage, estimated cost and latency records |
| Operator/reviewer actions | Workflow status, review decision, audit event and follow-up issues |

## System workflow

1. An operator creates or selects a claim and supplies known fields.
2. The operator uploads one or more supporting documents.
3. The API validates file size/type/content, detects duplicates, saves metadata and extracts text where supported.
4. The AI gateway selects a configured provider, processes bounded document chunks and returns structured fields with evidence.
5. Pydantic validation and evidence checks reject malformed or unsupported values; bounded retry is used where configured.
6. A distinct provider attempts independent verification. Deterministic rules compare supported labeled dates/amounts, check completeness and identify review issues.
7. The system persists results, model-run records and audit events. Incomplete or disputed claims are routed to a human reviewer.
8. The dashboard displays results, supporting documents, issues and review history for follow-up.

## Expected outcome and acceptance evidence

The expected outcome is a traceable initial-review workflow that reduces manual document triage while keeping coverage decisions with authorized people. The current implementation has automated backend tests, a mocked Playwright UI test and live local PostgreSQL/Compose flows documented in [the implementation status](IMPLEMENTATION_STATUS.md) and [the evaluation report](EVALUATION_REPORT.md). These checks do not establish completion of every CA4 scenario or production deployment; see those reports for the current limits.

Faculty title approval, user validation, complete evidence packs for all ten CA4 evaluation scenarios and Nimbus deployment evidence must be attached separately when available.
