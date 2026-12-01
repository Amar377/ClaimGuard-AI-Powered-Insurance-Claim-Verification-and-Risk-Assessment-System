# ClaimGuard — CA4 phase-by-phase coverage

This maps directly to the official CA4 Generative AI Foundations brief (CSB312). Complete the practical evidence and title-approval tasks before submission.

1. **Project Definition** — ClaimGuard title, problem, target users (claimant, claims operator, reviewer), inputs (forms, bills, accident reports, text), outputs (validated claim fields, missing data, contradictions), entities (claims, documents, model runs, audit events), actions (save, request information, reviewer decision). Obtain faculty title approval before formal development.
2. **Full-Stack Foundation** — React/Vite UI, FastAPI REST API, PostgreSQL/SQLAlchemy persistence, CRUD, development reviewer actor header; consequential decisions are guarded by identity label, open issues and explicit confirmation. Production authentication remains a deployment hardening requirement.
3. **LLM Gateway and API Integration** — `services/llm_gateway.py` integrates OpenAI, Gemini, Groq, optional Ollama; backend-only keys; timeout, retry, fallback, JSON response format, temperature/top-p/max tokens.
4. **Model Selection** — route by task type and input length; record selected provider/model and fallback reason; metrics persisted. Compare providers with the same sample set for the report.
5. **Prompt Engineering** — versioned system/user prompt layers in `services/prompts.py`; evidence-only extraction; untrusted source content explicitly labelled; zero-shot structured output. Add few-shot examples after evaluating representative claims and record version changes.
6. **Structured Output and Schema Validation** — Pydantic `ExtractedClaim` and `VerifyResult`; JSON parsing; schema validation; one bounded retry; controlled 422/502 failure.
7. **Multi-Stage AI Orchestration** — preprocess/extract → validate → independent verify → deterministic compare/rules → review state → persistence/audit. Large input chunking.
8. **Multi-Model Verification** — independent verification task uses a distinct routing preference; compares fields, detects conflicts, marks disagreement for human review. Ensure at least two providers are configured for demonstration.
9. **Deterministic Business Logic** — backend checks required fields, positive amount, unresolved issues, reviewer identity, explicit confirmation and allowed status transitions. AI cannot execute approve/reject.
10. **Cost, Token, Context Management** — estimated tokens, persisted token usage and approximate cost, monthly project budget guard, chunking and input cap. Cost estimates are demo approximations; update provider rates before formal reporting.
11. **Security and Failure Handling** — secrets server-side, upload type/size restrictions, SHA-256 duplicate document detection, prompt-injection isolation, provider retry/fallback and controlled failure. Production authentication, malware scanning, OCR and rate limiting should be hardened before public use.
12. **Database, Audit, Observability** — claims/documents/model_runs/audit_events tables; workflow/model/usage/error metadata; UI metrics and per-claim audit endpoint.
13. **Mandatory Evaluation** — evaluation catalogue includes all 10 tasks and a record endpoint. Run every case and save exact input, expected, actual, screenshot/log/database evidence and PASS/FAIL. Do not mark tests passed without evidence.
14. **ByteXL Nimbus Deployment** — deploy frontend/API/database on Nimbus, configure server-side environment secrets, CORS, persistent storage and networking; test full deployed workflow and record frontend URL. Nimbus credentials and deployment are account-specific and must be completed by the project owner.
15. **Final Report and Viva** — technical report in `REPORT_TEMPLATE.md` and viva notes in `VIVA_PREPARATION.md`; attach approval proof, user feedback, screenshots, full evaluation artifacts and verified deployment URL when available.

## Mandatory end-to-end path
User input → preprocessing → model selection → prompt engineering → LLM processing → structured output → schema validation → multi-model verification → business rules → authorization → database/action → audit log → frontend confirmation.
