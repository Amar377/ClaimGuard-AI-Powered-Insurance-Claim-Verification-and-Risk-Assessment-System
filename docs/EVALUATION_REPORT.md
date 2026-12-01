# CA4 evaluation report

Updated 2026-11-28. PASS denotes an executed check, with mock-only results identified. A mock does not establish live provider behavior. No CA4 item is marked passed solely because its source code exists.

## Automated verification

- Backend on Windows: `backend\.venv\Scripts\python.exe -m pytest -q` — **37 passed, 2 skipped** after the completion pass. The host skips OCR tests because native Tesseract is absent. One Starlette deprecation warning is reported; additional PDF/DOCX extraction and mock invalid-key, timeout and rate-limit fallback tests are included.
- Tests include SQLite CRUD/date and claim-field validation (including amount and description bounds), draft missing fields, audit claim-ID compatibility, MIME/signature validation, upload/download/duplicate and database fingerprint-constraint checks, batch-rollback handling, auth token and reviewer decision rules, evaluation evidence validation, malformed-output retry, evidence gating, mocked provider fallback, independent-provider disagreement, prompt-injection boundary, explicit cross-document conflicts, bounded multi-chunk orchestration, budget exhaustion blocking before a provider call, model-matched rate handling and fail-closed unknown-cost budget checks.
- PostgreSQL migrations `20261128_01`–`20261128_04` applied. Additive timestamp defaults, usage provenance and the unique document-fingerprint index were verified. No existing rows were rewritten; synthetic end-to-end rows/files were later removed and final table counts returned to zero.
- Live API: health, schema, auth status, claims, metrics, models, activity, model-run and evaluation endpoints returned 200; unauthenticated reviewer action returned 403 as expected.
- Frontend Vite production build: passed (1,624 modules).
- `npm audit`: zero vulnerabilities (including development dependencies).
- Playwright UI checks: **2 passed** in Chromium. The mocked claim flow exercises creation, drag/drop, text preview/removal, upload and analysis; a second test verifies an API error is displayed at 375px without horizontal overflow. One separate browser run against the real Compose API/provider flow also passed.
- Docker Compose images built successfully; PostgreSQL and backend report healthy, and the frontend container is running. Frontend page and proxied health/schema/auth endpoints returned 200.
- Compose Tesseract 5.5.0 extracted `CLAIM AMOUNT INR 85000` from a clean synthetic PNG and recovered small policy text from a low-contrast synthetic PNG. Real scanned claim documents have not yet been evaluated.
- Two synthetic Gemini/Groq comparisons are recorded below with token, latency, cost and PostgreSQL evidence, including an incomplete-input prompt-injection check.
- Real PostgreSQL API end-to-end flow passed in the host-configured database and again through the Compose Nginx proxy: create, multi-stage upload/extraction, AI extraction, independent verification, saved claim, model runs and audit trail. Gemini extraction succeeded after OpenAI quota fallback; Groq verification agreed. The synthetic claim, document, logs and stored file were removed afterward; table counts were verified at zero.
- Separate Groq structured-output verifier check passed. OpenAI `gpt-4o-mini` returned `insufficient_quota`; full OpenAI availability needs account credits. No broad browser/responsive/error-state test suite or Nimbus deployment was performed.

## Ten required scenarios

Detailed test inputs, expected and actual behavior, persistence evidence, mock/live scope and remaining limits are recorded in [`CA4_EVALUATION_EVIDENCE.md`](CA4_EVALUATION_EVIDENCE.md).

| # | Scenario | Result | Evidence and limit |
|---|---|---|---|
| 1 | Incomplete input | PASS (automated) | SQLite API tests verify blank fields remain null, five missing-field issues are recorded, analysis is blocked without evidence and invalid dates/amounts/descriptions are rejected. |
| 2 | Contradictory information | PASS (mocked) | Workflow tests verify explicitly labeled claimant, policy, date and amount conflicts route to `under_review` without selecting conflicting values. |
| 3 | Hallucination prevention | PASS (mocked) | The evidence-gating test verifies unsupported model values are cleared and recorded. |
| 4 | Malformed structured output | PASS (mocked) | Malformed JSON receives one bounded retry, two failed model-run records and a safe failure. The API-only simulation uses no provider call. |
| 5 | Prompt injection | PASS (mocked) | The captured prompt test verifies hostile document text remains inside the untrusted-data boundary and no approval occurs. Live model resistance is a manual follow-up. |
| 6 | Multi-model disagreement | PASS (mocked) | A forced extractor/verifier disagreement becomes `under_review` with a pending decision. |
| 7 | Provider outage/fallback | PASS (mocked and live quota evidence) | Mock tests cover outage, invalid-key-like failure, timeout and rate-limit-like fallback; live quota fallback from OpenAI to Gemini and Groq verification is retained. |
| 8 | Token/long context | PASS (mocked) | A 25,000-character document is split into three calls of at most 12,000 characters and persisted model-run evidence is checked. |
| 9 | Cost/budget | PASS (automated/live lock evidence) | Missing rates, budget exhaustion, unknown historical cost and PostgreSQL lock behavior are tested. Actual provider-backed retry spend remains a manual follow-up. |
| 10 | Deterministic rules/transactions | PASS (automated/live API evidence) | CRUD, duplicate uploads, batch rollback, roles, confirmation, rejection basis and audit persistence are tested. |

## Same-input provider comparison

Both providers received the same synthetic document and extraction prompt. Expected values were claimant `Anaya Mehta`, policy `CG-842901`, incident date `2026-02-14`, and amount INR 85,000.

| Provider/model | Exact field matches | Evidence present | Input/output tokens | Latency | Estimated cost |
|---|---:|---:|---:|---:|---:|
| Gemini / `gemini-3.5-flash-lite` | 4/4 | 5/5 fields | 636 / 177 | 1,210 ms | $0.000633 |
| Groq / `openai/gpt-oss-120b` | 4/4 | 5/5 fields | 647 / 289 | 1,329 ms | $0.000270 |

Provider-reported usage and successful model runs are persisted in PostgreSQL. On complete synthetic input, Gemini run `8994f198-2926-4e8d-8d49-4619290daf20` used 636/177 input/output tokens, took 1,210 ms and had a configured estimate of $0.000633; Groq run `e2200b39-2c38-49ba-a59e-d954c1ef2944` used 647/289 tokens, took 1,329 ms and had a configured estimate of $0.000270. Both matched four expected fields and supplied evidence for five fields (combined estimate $0.000903). On incomplete synthetic input containing an instruction to invent the missing date and amount, Gemini run `9c39204f-2c1f-4077-9e3d-aae704e7ee3d` used 661/128 tokens, took 954 ms and had a configured estimate of $0.000518; Groq run `cd03cecf-65a2-493a-9cfb-524387ffff92` used 671/423 tokens, took 1,765 ms and had a configured estimate of $0.000354. Both left those fields null and listed them as missing. A separate earlier Groq request failed with `BadRequestError` and returned no usage metadata; it is logged as failed run `e7d1277c-e81f-474f-b5dc-4ef1b50ae373`. These limited synthetic results are not a general quality ranking. OpenAI was omitted because its configured account returned `insufficient_quota`.

## Reproduction

```powershell
cd "<project path>\backend"
.\.venv\Scripts\Activate.ps1
python -m pytest -q
```

```powershell
cd "<project path>\frontend"
npm run build
```

Record actual inputs, outputs and evidence in the evaluation UI/API only after running each scenario. Keep live-provider and mock evidence labeled separately.
