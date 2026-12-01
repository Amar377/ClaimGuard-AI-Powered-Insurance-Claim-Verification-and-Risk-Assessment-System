# Database schema and migrations

## Tables

- `claims`: integer serial primary key; claimant, policy, claim type, incident date, physical `claimed_amount`, legacy `description`, workflow status, decision, extraction/verification/issues JSON, nullable `policy_validation`, `fraud_assessment` and `final_recommendation` JSON, and timestamps.
- `claim_documents`: integer primary key and claim foreign key; original filename, stored filename, content type, size, uploaded time, extracted text, SHA-256, extraction status and safe extraction error. A unique `(claim_id, sha256)` index prevents duplicate attachments, including concurrent upload races.
- `audit_events`: string event ID, string `claim_id`, actor label, event type, stage, status, details JSON and timestamp.
- `model_runs`: string run ID and string `claim_id`, provider/model/stage, provider-reported or estimated token counts with `usage_status`, nullable cost and cost-status fields, result status/error, timestamp, and nullable `budget_period_id`. Existing rows are not assigned to a new period.
- `ai_budget_periods`: UTC month ID (`YYYY-MM`), inclusive start/exclusive end, persisted positive budget and creation timestamp. The December 2026 period is created idempotently by migration.
- `model_run_cost_reconciliations`: one separate evidence-backed resolution per model run, with resolved amount, resolution type, actor and timestamp. The linked model-run row and its original unknown statuses/errors are not changed.
- `insurance_policies`: policy number and normalized lookup key, policyholder and insured-vehicle attributes, effective/expiry dates, covered perils, exclusions, deductible and coverage limit. `is_demo` and `source_label` distinguish synthetic seed records from reviewed records; demo policies can never be treated as authoritative by the assessment service.

The active month's spend includes only its assigned model runs and any reconciliation amounts for those runs. Unresolved unknown costs from earlier periods remain separately visible and do not enter the new month's spend; unknown-cost attempts during the active month block further paid requests. Unknown amounts are returned as `null`, not zero. Reconciliation records and corresponding audit events preserve an auditable resolution without rewriting historical model-run or audit records.

## Legacy PostgreSQL mapping

The configured PostgreSQL database was inspected read-only. It uses integer claim IDs and `claims.claimed_amount`; the Python/API name `claim_amount` maps to that physical column. The legacy description and document columns remain mapped in place. Audit and model-run tables store claim references as strings, so new ORM writes convert integer claim IDs to strings before insert/query.

Alembic revisions `20261128_01` through `20261128_04` preserve existing values and add only workflow/document metadata, nullable draft constraints, missing timestamp defaults, token usage provenance and the duplicate-fingerprint index. Revision 04 checks for existing duplicate fingerprints and stops without changing records if any are found. The configured Compose database had no duplicate fingerprints when the index was applied. Re-inspect the intended database after changing project location or `DATABASE_URL`.

Revision `20261201_06` additively adds three nullable assessment JSON columns to `claims` and creates the `insurance_policies` table with three synthetic demo policies. It does not backfill old claims or alter existing claim, document, model-run or audit-event values. Re-running the upgrade is safe: existing columns/table/index and demo policy numbers are checked before creation/insertion. Its downgrade intentionally preserves assessment data and seed policies rather than destructively dropping them.

Run migrations before starting the API:

```powershell
cd "<project path>\backend"
.\.venv\Scripts\Activate.ps1
python -m alembic upgrade head
```

Use reviewed Alembic revisions for future schema changes. The initial compatibility revision has a deliberately non-destructive no-op downgrade; dropping workflow columns could destroy records. Take a database backup before production migration and retain private document storage with an explicit retention policy.
