# Implementation Plan: FinaMboa Backend

## Overview

Implement the FinaMboa FastAPI backend as a layered monolith (routers → agents → services) with SQLAlchemy async ORM, Alembic migrations, three AI agents (ProspectBot, FinAdvisor, InsightManager), OCR pipeline, credit scoring, and a staff dashboard. The stack is Python 3.11 + FastAPI + SQLAlchemy async, targeting Railway deployment via Docker.

---

## Tasks

- [ ] 1. Project scaffold and configuration layer
  - Create the directory structure: `app/`, `app/routers/`, `app/agents/`, `app/services/`, `app/db/`, `tests/`
  - Write `app/config.py` using `pydantic-settings` with `Settings(BaseSettings)` for `ANTHROPIC_API_KEY`, `DATABASE_URL`, `OCR_ENGINE`, and `ENVIRONMENT`; process must exit with code 1 if any required variable is missing
  - Write `app/main.py` with FastAPI app instantiation, CORS middleware (`Access-Control-Allow-Origin: *`), global exception handler (structured JSON log), and router registration stubs
  - Write `Dockerfile` (python:3.11-slim base) and `railway.toml` / `Procfile` for `uvicorn` startup
  - Write `pytest.ini` with `asyncio_mode = auto`
  - _Requirements: 11.1, 11.4, 11.5, 11.6_

  - [ ] 1.1 Create project directory structure and `app/config.py`
    - Scaffold all directories with `__init__.py` files
    - Implement `Settings` class with all four env vars and startup exit-on-missing logic
    - _Requirements: 11.1_

  - [ ] 1.2 Implement `app/main.py` with CORS, global exception handler, and startup log
    - Register CORS middleware with `*` origin
    - Add global exception handler emitting single-line JSON to stdout
    - Log startup message confirming `ENVIRONMENT`, DB backend, and OCR engine
    - _Requirements: 11.5, 11.6, 11.7_

  - [ ]* 1.3 Write property test for required env var validation (Property 14)
    - **Property 14: Required environment variable validation**
    - **Validates: Requirements 11.1**
    - Spawn subprocess with each required var missing; assert non-zero exit code

  - [ ]* 1.4 Write property test for CORS headers on all endpoints (Property 15)
    - **Property 15: CORS headers on all endpoints**
    - **Validates: Requirements 11.5**
    - Use Hypothesis to generate arbitrary endpoint paths; assert `Access-Control-Allow-Origin: *` present

  - [ ]* 1.5 Write property test for structured JSON exception logging (Property 16)
    - **Property 16: Structured JSON exception logging**
    - **Validates: Requirements 11.6**
    - Trigger unhandled exception; assert log output is valid single-line JSON with required fields

- [ ] 2. Database layer — models, engine, and migrations
  - Write `app/db/database.py`: async engine factory, session factory, startup migration runner (Alembic), DB reachability check with 3 retries × 1s
  - Write `app/db/models.py`: all SQLAlchemy ORM models (`Session`, `Message`, `Prospect`, `OCRResult`, `Score`, `CoachingAdvice`, `Report`, `LexiFinanceLog`) with UUID PKs and correct relationships
  - Initialise Alembic (`alembic init alembic/`) and write the initial migration
  - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.6_

  - [ ] 2.1 Write `app/db/models.py` with all ORM models
    - All PKs as server-side `uuid4`
    - `Session.last_active_at` updated on every message
    - `Score` retains history (up to 10 per prospect)
    - `Report` deleted on new OCR or Score for same prospect
    - `LexiFinanceLog` standalone (no FK)
    - _Requirements: 10.1, 10.4_

  - [ ] 2.2 Write `app/db/database.py` with async engine, session factory, and startup checks
    - `DATABASE_URL` selects SQLite (`aiosqlite`) or PostgreSQL (`asyncpg`) automatically
    - Startup: run Alembic migrations, then verify DB reachability (3 retries × 1s); exit code 1 on failure
    - _Requirements: 10.2, 10.3, 10.6_

  - [ ]* 2.3 Write property test for DB transaction atomicity on write failure (Property 13)
    - **Property 13: DB transaction atomicity on write failure**
    - **Validates: Requirements 10.5**
    - Mock DB write to raise mid-transaction; assert no partial records remain and HTTP 500 returned

- [ ] 3. Service layer — LLM, OCR, and Scoring
  - Implement the three services that the agent layer depends on before writing any agent code

  - [ ] 3.1 Implement `app/services/llm_service.py`
    - `async def complete(prompt, system, max_tokens=1024) -> str`
    - Wrap Anthropic client with `tenacity` (3 retries, exponential backoff, max 30s total)
    - Raise `LLMServiceError` on exhausted retries
    - _Requirements: 2.6, 5.6, 7.5, 9.7_

  - [ ] 3.2 Implement `app/services/ocr_service.py`
    - `async def extract_momo_fields(image_bytes, mime_type) -> OCRResult`
    - Select engine from `OCR_ENGINE` env var (`tesseract` or `gpt-vision`)
    - 30s timeout; raise `OCRServiceError` on failure
    - Return per-field confidence scores
    - _Requirements: 3.2, 3.3, 3.7_

  - [ ] 3.3 Implement `app/services/scoring_service.py` as a pure function
    - `def compute_score(income_range, activity_type, fields_answered, ocr_transaction_volume) -> ScoringResult`
    - Default weights: `w_income=0.35`, `w_volume=0.25`, `w_activity=0.20`, `w_fields=0.10`, `w_bonus=0.10`
    - When `ocr_transaction_volume is None`: set `w_volume=0.0`, redistribute 0.25 proportionally to remaining factors; set `partial_score=True`
    - Return `ScoringResult` with `value` (0–100 int), `partial_score` (bool), `factor_weights` (dict)
    - _Requirements: 4.2, 4.3, 4.6_

  - [ ]* 3.4 Write property test for credit score weight invariant (Property 5)
    - **Property 5: Credit score weight invariant (full and partial)**
    - **Validates: Requirements 4.2, 4.3, 4.6**
    - Use Hypothesis `@given` over all valid input combinations; assert weights sum to 1.0 (±1e-9), each weight meets minimum, `value` in [0, 100], `partial_score` and `w_volume=0.0` when OCR absent

  - [ ]* 3.5 Write property test for eligibility classification correctness (Property 6)
    - **Property 6: Eligibility classification correctness**
    - **Validates: Requirements 6.2, 6.3, 6.4**
    - Use Hypothesis `@given(st.integers(min_value=0, max_value=100))`; assert classification boundaries and `improvement_actions` count (2–4) for non-Eligible scores

- [ ] 4. Checkpoint — service layer complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 5. Chat session router and ProspectBot agent
  - Implement `app/routers/chat.py` and `app/agents/prospect_bot.py`

  - [ ] 5.1 Implement `app/routers/chat.py` with session and message endpoints
    - `POST /chat/session` — create Session, return UUID `session_id`
    - `POST /chat/message` — validate session (existence + 24h expiry), reject whitespace messages (HTTP 422), delegate to ProspectBot, persist both user and assistant messages, return response
    - `GET /chat/session/{session_id}/history` — return messages ordered by `created_at` ascending
    - `POST /chat/session/{session_id}/upload` — validate MIME type and size (≤5 MB), delegate to OCR pipeline
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 3.1, 3.5, 3.6_

  - [ ] 5.2 Implement `app/agents/prospect_bot.py`
    - `async def handle_message(session, user_message, db) -> str`
    - Detect language from keywords ("English", "Anglais", "Pidgin", "Français"); update `Session.language`
    - Send opening greeting in French on first message
    - Drive 4-field qualification flow (name, activity_type, income_range, product_interest) in ≤5 turns using LLM
    - On qualification complete: persist `Prospect` record, trigger `compute_score` asynchronously
    - LLM failure fallback: return hardcoded message per language (FR/EN/Pidgin), log error, keep session active
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [ ] 5.3 Implement OCR upload pipeline in `app/routers/chat.py` and wire to `ocr_service`
    - On valid upload: call `ocr_service.extract_momo_fields`, persist `OCRResult`, trigger score recomputation if Prospect exists
    - Include `warnings` array for fields with confidence < 0.6
    - On OCR failure: HTTP 422, log with session_id, keep session active
    - _Requirements: 3.2, 3.3, 3.4, 3.7, 4.7_

  - [ ]* 5.4 Write property test for whitespace message rejection (Property 3)
    - **Property 3: Whitespace message rejection**
    - **Validates: Requirements 1.6**
    - Use Hypothesis to generate strings of whitespace characters; assert HTTP 422 and message absent from history

  - [ ]* 5.5 Write integration test for session isolation (Property 1)
    - **Property 1: Session isolation**
    - **Validates: Requirements 1.7**
    - Create two sessions, send messages to each; assert histories are disjoint

  - [ ]* 5.6 Write integration test for message persistence and ordering (Property 2)
    - **Property 2: Message persistence and ordering round-trip**
    - **Validates: Requirements 1.4, 1.5**
    - Send N messages; assert all returned with correct role, content, non-null `created_at`, ordered ascending

  - [ ]* 5.7 Write integration test for OCR round-trip consistency (Property 4)
    - **Property 4: OCR data round-trip consistency**
    - **Validates: Requirements 3.8**
    - Upload mock screenshot; assert DB fields equal fields returned by `GET /dashboard/prospects/{prospect_id}`

- [ ] 6. FinAdvisor router and agent
  - Implement `app/routers/advisor.py` and `app/agents/fin_advisor.py`

  - [ ] 6.1 Implement `app/agents/fin_advisor.py` — LexiFinance sub-feature
    - `async def explain_term(term, language, db) -> LexiFinanceResponse`
    - Validate `language` in {"FR", "Pidgin"}; return HTTP 422 otherwise (before LLM call)
    - LLM prompt instructs Pidgin vocabulary when `language="Pidgin"`
    - On LLM failure: return hardcoded fallback for all 7 supported terms in both languages; set `fallback=True`
    - Persist `LexiFinanceLog` record (term, language, used_fallback, response_latency_ms) on every request
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_

  - [ ] 6.2 Implement `app/agents/fin_advisor.py` — SmartScorer sub-feature
    - `async def get_score_interpretation(prospect_id, db) -> ScoreInterpretationResponse`
    - Fetch most recent Score; classify by thresholds (70–100 Eligible, 40–69 Conditionally Eligible, 0–39 Not Eligible)
    - Populate `recommendation` (product + max XAF) for Eligible; `improvement_actions` (2–4 items) for others
    - Include `partial_score_notice` when `partial_score=True`
    - Return interpretation in Prospect's Session language
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7_

  - [ ] 6.3 Implement `app/agents/fin_advisor.py` — CoachMboa sub-feature
    - `async def get_coaching_advice(prospect_id, db) -> CoachingAdviceResponse`
    - LLM prompt references `activity_type`, `income_range`, and Score `value`; instructs distinct titles
    - Return 2–4 advice items in Prospect's Session language
    - On LLM failure: return 2 hardcoded fallback items by `activity_type`; log error
    - Persist `CoachingAdvice` record on success
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

  - [ ] 6.4 Implement `app/routers/advisor.py` wiring all three sub-features
    - `POST /advisor/lexifinance` → `fin_advisor.explain_term`
    - `GET /advisor/score/{prospect_id}` → `fin_advisor.get_score_interpretation`
    - `POST /advisor/coach` → `fin_advisor.get_coaching_advice`
    - _Requirements: 5.1, 6.1, 7.1_

  - [ ]* 6.5 Write property test for invalid language rejection in LexiFinance (Property 18)
    - **Property 18: Invalid language rejection in LexiFinance**
    - **Validates: Requirements 5.5**
    - Use Hypothesis to generate strings not in {"FR", "Pidgin"}; assert HTTP 422 without LLM invocation

  - [ ]* 6.6 Write integration test for LexiFinance log completeness (Property 11)
    - **Property 11: LexiFinance log completeness**
    - **Validates: Requirements 5.7**
    - Call `POST /advisor/lexifinance` (LLM path and fallback path); assert `LexiFinanceLog` record exists with correct fields and positive `response_latency_ms`

  - [ ]* 6.7 Write property test for coaching advice items validity (Property 12)
    - **Property 12: Coaching advice items validity**
    - **Validates: Requirements 7.1, 7.2**
    - Use Hypothesis with mocked LLM; assert `advice_items` length in [2, 4] and all titles distinct

- [ ] 7. InsightManager router and agent
  - Implement `app/routers/dashboard.py` and `app/agents/insight_manager.py`

  - [ ] 7.1 Implement `app/agents/insight_manager.py` — KPI and prospect list
    - `async def get_kpis(db) -> KPIResponse`
    - Single DB query pass: `total_prospects`, `by_classification` counts, `average_score` (2 dp, null if none), `new_last_24h`
    - `async def list_prospects(page, page_size, db) -> PaginatedProspectResponse`
    - Validate `page ≥ 1`, `1 ≤ page_size ≤ 100`; return HTTP 422 otherwise
    - Order by `created_at` descending; include `total_count` and `total_pages`
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6_

  - [ ] 7.2 Implement `app/agents/insight_manager.py` — prospect detail and report
    - `async def get_prospect_detail(prospect_id, db) -> ProspectDetailResponse`
    - Return `personal_info`, `qualification_answers`, `ocr_fields`, `score`, `eligibility_classification`, `coaching_advice` (most recent or empty array)
    - `async def get_or_generate_report(prospect_id, db) -> ReportResponse`
    - Cache hit (Report exists, `generated_at` within 60 min): return with `from_cache=True`
    - Cache miss: call LLM for 150–300 word French summary; persist Report; return with `from_cache=False`
    - On LLM failure: return structured fallback from stored fields; `from_cache=False`; log error
    - Delete Report record when new OCR or Score linked to prospect
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7_

  - [ ] 7.3 Implement `app/routers/dashboard.py` wiring InsightManager
    - `GET /dashboard/kpis` → `insight_manager.get_kpis`
    - `GET /dashboard/prospects` → `insight_manager.list_prospects`
    - `GET /dashboard/prospects/{prospect_id}` → `insight_manager.get_prospect_detail`
    - `GET /dashboard/prospects/{prospect_id}/report` → `insight_manager.get_or_generate_report`
    - _Requirements: 8.1, 8.4, 9.1, 9.2_

  - [ ]* 7.4 Write property test for KPI classification counts consistency (Property 9)
    - **Property 9: KPI classification counts consistency**
    - **Validates: Requirements 8.1**
    - Use Hypothesis to seed in-memory SQLite with arbitrary prospect/score combinations; assert `by_classification` values sum to total scored prospects

  - [ ]* 7.5 Write property test for pagination slice correctness and invalid parameter rejection (Property 10)
    - **Property 10: Pagination slice correctness and invalid parameter rejection**
    - **Validates: Requirements 8.5, 8.6**
    - Use Hypothesis `@given(N, page, page_size)`; assert `data` length equals `min(page_size, max(0, N-(page-1)*page_size))` and `total_count=N`; assert HTTP 422 for invalid params

  - [ ]* 7.6 Write integration test for report cache freshness (Property 7)
    - **Property 7: Report cache freshness**
    - **Validates: Requirements 9.4**
    - Call report endpoint twice within 60 min with no intervening updates; assert `from_cache=True` and identical `report_text`

  - [ ]* 7.7 Write integration test for report cache invalidation on data update (Property 8)
    - **Property 8: Report cache invalidation on data update**
    - **Validates: Requirements 9.5**
    - Create cached report; link new OCR or Score; assert next call returns `from_cache=False`

  - [ ]* 7.8 Write property test for generated report word count (Property 17)
    - **Property 17: Generated report word count**
    - **Validates: Requirements 9.3**
    - Mock LLM; use Hypothesis to vary prospect inputs; assert `report_text` word count in [150, 300]

- [ ] 8. Checkpoint — agent and router layer complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 9. Health check endpoint and deployment artifacts
  - Implement `app/routers/health.py` and finalise Docker/Railway configuration

  - [ ] 9.1 Implement `GET /health` endpoint in `app/routers/health.py`
    - Return HTTP 200 `{"status": "ok"}` when DB is reachable
    - Return HTTP 503 `{"status": "degraded", "reason": "db_unavailable"}` within 2s when DB is unreachable
    - _Requirements: 11.2, 11.3_

  - [ ] 9.2 Finalise `Dockerfile` and `railway.toml`
    - Multi-stage build not required; use `python:3.11-slim`
    - `CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]`
    - Ensure `docker build` + `docker run` produces a running API with only env vars as external config
    - _Requirements: 11.4_

- [ ] 10. Integration wiring and end-to-end validation
  - Wire all components together and run the full integration test suite

  - [ ] 10.1 Write full ProspectBot qualification flow integration test
    - 4-field qualification in ≤5 turns against in-memory SQLite
    - Assert Prospect record created and Score computed within 5s
    - _Requirements: 2.3, 2.4, 4.1_

  - [ ] 10.2 Write upload → OCR → score recomputation pipeline integration test
    - Upload mock image → assert OCRResult persisted → assert new Score computed and old Score retained
    - _Requirements: 3.4, 4.7_

  - [ ] 10.3 Write dashboard KPI endpoint integration test with seeded data
    - Seed DB with known prospect/score distribution; assert KPI values match expected counts
    - _Requirements: 8.1, 8.2, 8.3_

- [ ] 11. Final checkpoint — all tests pass
  - Ensure all tests pass, ask the user if questions arise.

---

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP delivery
- Each task references specific requirements for traceability
- Checkpoints (tasks 4, 8, 11) ensure incremental validation at layer boundaries
- Property tests use Hypothesis with `@settings(max_examples=100)` and a comment referencing the design property number
- Unit tests cover all LLM fallback paths, OCR failure paths, and HTTP error responses
- The scoring service (`scoring_service.py`) is a pure function — no DB or LLM dependency — making it the highest-confidence component to test first
- `OCR_ENGINE` env var selects Tesseract vs GPT Vision at runtime; tests mock the engine interface
- SQLite (dev) and PostgreSQL (prod) are selected automatically via `DATABASE_URL` — no code changes needed

---

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["1.3", "1.4", "1.5", "2.1"] },
    { "id": 2, "tasks": ["2.2", "3.3"] },
    { "id": 3, "tasks": ["2.3", "3.1", "3.2", "3.4", "3.5"] },
    { "id": 4, "tasks": ["5.1", "5.2", "6.1", "6.2", "6.3", "7.1", "7.2"] },
    { "id": 5, "tasks": ["5.3", "5.4", "5.5", "5.6", "5.7", "6.4", "6.5", "6.6", "6.7", "7.3", "7.4", "7.5", "7.6", "7.7", "7.8"] },
    { "id": 6, "tasks": ["9.1", "9.2", "10.1", "10.2", "10.3"] }
  ]
}
```
