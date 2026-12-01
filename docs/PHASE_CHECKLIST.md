# Phase completion tracker

Use this as a real checklist; source code presence is not the same as evidence that a phase is verified.

- [x] Phase 1: project definition documented in `PROJECT_DEFINITION.md`; [ ] faculty title approval and proposal submission.
- [x] Phase 2: API/PostgreSQL CRUD and frontend-to-API proxy tested in Compose; production auth decision documented. One live browser flow and a repeatable mocked UI test pass; broader responsive/error coverage and production auth deployment remain unverified.
- [ ] Phase 3: at least 3 provider accounts configured; calls, retries, rate-limit and usage logs tested; optional Ollama documented.
- [ ] Phase 4: routing and fallback tested; same-task model comparison table captured.
- [x] Phase 5: versioned prompts and zero/few-shot strategy are implemented and documented; live adversarial prompt testing remains.
- [x] Phase 6: valid/invalid JSON, missing fields, type/range errors, evidence gating and bounded retry are covered by automated tests.
- [x] Phase 7: full orchestration traced in a live PostgreSQL and Compose flow with audit/model-run rows; synthetic records cleaned up.
- [ ] Phase 8: independent provider verification and disagreement demonstrated.
- [ ] Phase 9: authorization, limit, duplicate and confirmation constraints demonstrated.
- [ ] Phase 10: budget-boundary and chunking checks pass; full concurrent API, fallback-spend, and long-context provider evidence remain.
- [ ] Phase 11: injection, outage, timeout, rate-limit, invalid key and duplicate file/action cases demonstrated.
- [x] Phase 12: claim/document/model/audit persistence was verified in PostgreSQL and the Compose database.
- [ ] Phase 13: test inputs, expected and actual outcomes are recorded in `CA4_EVALUATION_EVIDENCE.md`; live-provider, screenshot and other evidence gaps remain.
- [ ] Phase 14: local Docker Compose passed; ByteXL Nimbus deployment still needs account/workspace access.
- [ ] Phase 15: technical report and viva notes are prepared; screenshots, submission artifacts and verified deployed frontend URL remain.
