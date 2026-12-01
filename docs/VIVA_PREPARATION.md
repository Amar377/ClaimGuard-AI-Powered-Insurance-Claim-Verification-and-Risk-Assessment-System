# Viva preparation

1. **Why GenAI?** Claim documents are unstructured and vary in layout; LLMs help extract semantic fields, while deterministic rules protect decisions.
2. **Why multiple models?** Routing balances cost/context/latency and fallback improves availability; independent verification reduces reliance on one model.
3. **Why Pydantic?** It enforces types, required fields and ranges before data is used.
4. **What if models disagree?** Preserve conflict evidence and send the claim to a human reviewer; do not pick a value arbitrarily.
5. **How is prompt injection handled?** Uploaded content is explicitly marked as untrusted data and cannot override system instructions; backend rules remain authoritative.
6. **How do you prevent hallucinations?** Evidence-only extraction, null for unknown values, evidence snippets, independent verification and no unsupported policy facts.
7. **What is deterministic logic?** Ordinary backend code checks required fields, amounts, status, reviewer identity and confirmation.
8. **How are costs managed?** Estimate tokens, log provider usage and approximate cost, enforce a configured monthly budget and route by task.
9. **How is long input handled?** Split documents into bounded chunks, label them and pass bounded context.
10. **Why PostgreSQL?** Persistent relational records and traceable claim/document/model/audit relationships.
11. **What remains for production?** Full authentication/RBAC, Nimbus deployment, OCR for scanned PDFs, encrypted storage, provider rate verification, migrations and monitoring.
12. **What did you personally implement?** Be prepared to walk through each file, endpoint, test, model call and deployment setting. Never claim an unrun test passed.

## Project explanation and demo sequence

ClaimGuard is an academic decision-support prototype for collecting claim details, extracting fields from supporting documents, checking structured output, attempting independent model verification, and routing issues for human review. React/Vite provides the workspace, FastAPI applies request validation and backend rules, SQLAlchemy maps the workflow onto PostgreSQL, and audit events/model runs record actions and usage. The ORM property `claim_amount` maps to the existing physical `claimed_amount` column.

For a demo, start PostgreSQL, the backend and frontend; confirm database health; create a test claim; attach a text, PDF or DOCX document; run analysis with configured providers; inspect issues, evidence and audit history; show a review state for unresolved issues; and explain the evaluation evidence and remaining limitations.

State limitations honestly: production authentication, complete insurer policy integration, representative scanned-PDF OCR, deterministic comparison of incident descriptions, Nimbus deployment evidence and live-provider scenario evaluation are incomplete. Current deterministic cross-document checks require explicit labels. Estimated provider cost is approximate. A reviewer must make consequential claim decisions.

## Current implementation notes

- The existing PostgreSQL `claimed_amount` field is mapped to `claim_amount`; additive Alembic revisions `20261128_01` through `20261128_04` preserve existing rows and add a unique document fingerprint guard.
- Production API access uses signed bearer tokens and operator/reviewer/admin roles when configured. Local `X-Actor` values are demo labels only.
- The gateway supports OpenAI, Gemini, Groq and optional Ollama. A live claim extraction and independent verification completed with Gemini and Groq after OpenAI quota fallback. OpenAI remains unverified until account credits are available; real disagreement and adversarial scenarios remain untested.
- Long documents are split into bounded chunks. Extracted values need evidence quotes; explicitly labeled claimant, policy, date and amount conflicts are surfaced for human review.
- No provider prices are embedded in application code. Model-matched standard rates in the backend environment were checked against official provider pricing on 2026-11-28; verify them before deployment.
- Tesseract OCR requires a native executable. The environment used for this verification did not have Tesseract installed.
- State the current automated results accurately: 37 backend tests passed and 2 OCR tests skipped on the host because Tesseract is absent, the frontend production build passed, and mock/live evidence exists for the ten scenario areas. Real adversarial provider behavior, representative OCR, broad browser testing and Nimbus deployment remain incomplete.
