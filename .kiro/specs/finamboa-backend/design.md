# Design Document — FinaMboa Backend

## Overview

FinaMboa is a multi-agent AI backend for African financial institutions in Cameroon. It exposes a FastAPI REST API that powers three AI agents — **ProspectBot**, **FinAdvisor**, and **InsightManager** — through a simulated WhatsApp chat interface. The MVP is scoped for a 48-hour delivery window and must be deployable on Railway with zero code changes between local (SQLite) and cloud (PostgreSQL/Supabase) environments.

### Goals

- Qualify financial prospects through a multilingual conversational flow (FR / EN / Pidgin)
- Extract transaction data from Mobile Money screenshots via OCR
- Compute preliminary credit scores and serve them with human-readable interpretations
- Provide financial coaching and jargon explanations via LLM
- Expose a staff dashboard with KPIs, paginated prospect lists, and auto-generated reports
- Be fully configurable via environment variables and deployable as a Docker container on Railway

### Non-Goals (MVP)

- Real WhatsApp Business API integration
- Live Mobile Money API connections
- Multi-tenancy (multiple institutions)
- Custom model fine-tuning

---

## Architecture

The system follows a **layered monolith** pattern — a single FastAPI process with clearly separated layers. This is the right choice for a 48-hour MVP: no distributed systems overhead, straightforward Railway deployment, and easy to evolve into microservices later.

```mermaid
graph TD
    Client["Client (Browser / WhatsApp Simulator)"]
    API["FastAPI Application\n(main.py + routers)"]
    AgentLayer["Agent Layer\n(ProspectBot · FinAdvisor · InsightManager)"]
    LLMService["LLM Service\n(Anthropic Claude Sonnet)"]
    OCRService["OCR Service\n(Tesseract / GPT Vision)"]
    DB["Database Layer\n(SQLAlchemy ORM)"]
    DBBackend["DB Backend\nSQLite (dev) · PostgreSQL (prod)"]

    Client -->|HTTP REST| API
    API --> AgentLayer
    AgentLayer --> LLMService
    AgentLayer --> OCRService
    AgentLayer --> DB
    DB --> DBBackend
```

### Request Lifecycle

1. HTTP request arrives at a FastAPI router
2. Pydantic validates the request body / path / query parameters
3. The router delegates to the appropriate agent or service
4. The agent reads/writes state via the DB layer (SQLAlchemy async session)
5. If LLM or OCR is needed, the agent calls the corresponding service with retry logic (tenacity)
6. The response is serialised by Pydantic and returned to the client
7. All unhandled exceptions are caught by a global exception handler and logged as structured JSON

### Deployment Architecture

```
Railway Service
└── Docker container (python:3.11-slim)
    ├── uvicorn (ASGI server, port 8000)
    ├── FastAPI app
    └── SQLite file (dev) OR Supabase PostgreSQL (prod via DATABASE_URL)
```

---

## Components and Interfaces

### Router Layer (`app/routers/`)

| Module | Prefix | Responsibility |
|---|---|---|
| `chat.py` | `/chat` | Session creation, message exchange, file upload |
| `advisor.py` | `/advisor` | LexiFinance, SmartScorer, CoachMboa |
| `dashboard.py` | `/dashboard` | KPI data, prospect list, prospect detail, report |
| `health.py` | `/` | Health check |

### Agent Layer (`app/agents/`)

#### ProspectBot (`prospect_bot.py`)

Manages the qualification conversation. Responsibilities:
- Detect language preference from user messages
- Drive the 4-field qualification flow (name, activity_type, income_range, product_interest) within ≤5 turns
- Invoke the LLM to determine when all fields are collected
- Persist the Prospect record on completion
- Trigger credit scoring asynchronously

Key interface:
```python
async def handle_message(session: Session, user_message: str, db: AsyncSession) -> str
```

#### FinAdvisor (`fin_advisor.py`)

Three sub-features, each a standalone function:
```python
async def explain_term(term: str, language: str, db: AsyncSession) -> LexiFinanceResponse
async def get_score_interpretation(prospect_id: UUID, db: AsyncSession) -> ScoreInterpretationResponse
async def get_coaching_advice(prospect_id: UUID, db: AsyncSession) -> CoachingAdviceResponse
```

#### InsightManager (`insight_manager.py`)

Read-heavy service for the staff dashboard:
```python
async def get_kpis(db: AsyncSession) -> KPIResponse
async def list_prospects(page: int, page_size: int, db: AsyncSession) -> PaginatedProspectResponse
async def get_prospect_detail(prospect_id: UUID, db: AsyncSession) -> ProspectDetailResponse
async def get_or_generate_report(prospect_id: UUID, db: AsyncSession) -> ReportResponse
```

### Service Layer (`app/services/`)

#### LLM Service (`llm_service.py`)

Wraps the Anthropic client with retry logic and fallback handling:
```python
async def complete(prompt: str, system: str, max_tokens: int = 1024) -> str
```
- Uses `tenacity` with exponential backoff (3 retries, max 30s total)
- Raises `LLMServiceError` on exhausted retries (callers handle fallback)

#### OCR Service (`ocr_service.py`)

Abstracts Tesseract and GPT Vision behind a common interface:
```python
async def extract_momo_fields(image_bytes: bytes, mime_type: str) -> OCRResult
```
- Selects engine based on `OCR_ENGINE` env var
- Returns `OCRResult` with per-field confidence scores
- Raises `OCRServiceError` on timeout (30s) or engine failure

#### Scoring Service (`scoring_service.py`)

Pure function — no I/O, fully testable:
```python
def compute_score(
    income_range: str,
    activity_type: str,
    fields_answered: int,
    ocr_transaction_volume: float | None,
) -> ScoringResult
```

### Configuration (`app/config.py`)

Uses `pydantic-settings` to read and validate all env vars at startup:
```python
class Settings(BaseSettings):
    ANTHROPIC_API_KEY: str
    DATABASE_URL: str = "sqlite+aiosqlite:///./finamboa.db"
    OCR_ENGINE: Literal["tesseract", "gpt-vision"] = "tesseract"
    ENVIRONMENT: Literal["development", "production"] = "development"
```
Process exits with code 1 if any required variable is missing.

### Database Layer (`app/db/`)

- `database.py` — async engine + session factory, startup migration runner
- `models.py` — SQLAlchemy ORM models
- `alembic/` — migration scripts

---

## Data Models

### Entity Relationship Diagram

```mermaid
erDiagram
    Session {
        UUID id PK
        string language
        datetime created_at
        datetime last_active_at
    }
    Message {
        UUID id PK
        UUID session_id FK
        string role
        text content
        datetime created_at
    }
    Prospect {
        UUID id PK
        UUID session_id FK
        string name
        string activity_type
        string income_range
        string product_interest
        string language
        datetime created_at
    }
    OCRResult {
        UUID id PK
        UUID prospect_id FK
        decimal transaction_amount
        date transaction_date
        string sender_id
        string receiver_id
        string transaction_type
        json confidence_scores
        datetime created_at
    }
    Score {
        UUID id PK
        UUID prospect_id FK
        int value
        boolean partial_score
        json factor_weights
        datetime computed_at
    }
    CoachingAdvice {
        UUID id PK
        UUID prospect_id FK
        json advice_items
        string language
        datetime created_at
    }
    Report {
        UUID id PK
        UUID prospect_id FK
        text report_text
        datetime generated_at
    }
    LexiFinanceLog {
        UUID id PK
        string term
        string language
        boolean used_fallback
        int response_latency_ms
        datetime created_at
    }

    Session ||--o{ Message : "has many"
    Session ||--o| Prospect : "has one"
    Prospect ||--o| OCRResult : "has one"
    Prospect ||--o{ Score : "has many"
    Prospect ||--o{ CoachingAdvice : "has many"
    Prospect ||--o| Report : "has one"
```

### SQLAlchemy Model Notes

- All primary keys are `UUID` (generated server-side with `uuid4`)
- `Session.last_active_at` is updated on every message; sessions inactive >24h return 404
- `Score` table retains history (up to 10 per prospect); queries always fetch `ORDER BY computed_at DESC LIMIT 1` for the "current" score
- `Report` is deleted (invalidated) when a new `OCRResult` or `Score` is linked to the same prospect
- `LexiFinanceLog` has no foreign keys — it is a standalone audit log

### Credit Scoring Formula

```
score = round(
    w_income   * income_score(income_range)       +   # weight ≥ 0.30
    w_volume   * volume_score(ocr_volume)          +   # weight ≥ 0.25 (0.0 if partial)
    w_activity * activity_score(activity_type)     +   # weight ≥ 0.20
    w_fields   * (fields_answered / 4)             +   # weight ≥ 0.10
    w_bonus    * bonus_score()                         # remainder
)
```

Default weights (sum = 1.0): `w_income=0.35`, `w_volume=0.25`, `w_activity=0.20`, `w_fields=0.10`, `w_bonus=0.10`

When `partial_score=True` (no OCR data): `w_volume=0.0`, remaining 0.25 redistributed proportionally to the other four factors.

### Eligibility Classification Thresholds

| Score Range | Classification | Recommendation |
|---|---|---|
| 70–79 | Eligible | Max credit 200,000 XAF |
| 80–89 | Eligible | Max credit 350,000 XAF |
| 90–100 | Eligible | Max credit 500,000 XAF |
| 40–69 | Conditionally Eligible | 2–4 improvement actions |
| 0–39 | Not Eligible | 2–4 improvement actions |

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Session isolation

*For any* two distinct sessions and any messages sent to each, the message history returned by `GET /chat/session/{id}/history` for one session SHALL contain no messages that were sent in the other session.

**Validates: Requirements 1.7**

---

### Property 2: Message persistence and ordering round-trip

*For any* valid session and any sequence of N non-empty user messages (each ≤1,000 characters), after all messages are sent successfully, `GET /chat/session/{id}/history` SHALL return all N user messages plus their assistant replies, each with the correct `role`, `content`, and a non-null `created_at`, ordered strictly ascending by `created_at`.

**Validates: Requirements 1.4, 1.5**

---

### Property 3: Whitespace message rejection

*For any* string composed entirely of whitespace characters (space, tab, newline, or the empty string), `POST /chat/message` SHALL return HTTP 422 and the message SHALL NOT appear in the session history.

**Validates: Requirements 1.6**

---

### Property 4: OCR data round-trip consistency

*For any* valid MoMo screenshot uploaded to a valid session, the set of field values stored in the DB after OCR extraction SHALL equal the set of field values returned by `GET /dashboard/prospects/{prospect_id}` for the same prospect.

**Validates: Requirements 3.8**

---

### Property 5: Credit score weight invariant (full and partial)

*For any* combination of prospect inputs (income range, activity type, fields answered, and optional OCR transaction volume):
- The factor weights in the returned `factor_weights` object SHALL sum to exactly 1.0 (within floating-point tolerance of 1e-9)
- Each individual factor weight SHALL satisfy its minimum constraint (income ≥ 0.30, activity ≥ 0.20, fields ≥ 0.10; volume ≥ 0.25 when OCR data is present, exactly 0.0 when absent)
- The resulting `value` SHALL be an integer in the range [0, 100]
- When OCR data is absent, `partial_score` SHALL be `true` and the volume weight SHALL be exactly 0.0, with the remaining weights summing to 1.0

**Validates: Requirements 4.2, 4.3, 4.6**

---

### Property 6: Eligibility classification correctness

*For any* score value `v` in [0, 100], the `eligibility_classification` returned by `GET /advisor/score/{prospect_id}` SHALL be:
- Exactly `"Eligible"` if and only if `70 ≤ v ≤ 100`
- Exactly `"Conditionally Eligible"` if and only if `40 ≤ v ≤ 69`
- Exactly `"Not Eligible"` if and only if `0 ≤ v ≤ 39`

Furthermore, when `v` is in [40, 69] or [0, 39], the `improvement_actions` array SHALL contain between 2 and 4 items (inclusive).

**Validates: Requirements 6.2, 6.3, 6.4**

---

### Property 7: Report cache freshness

*For any* prospect, if `GET /dashboard/prospects/{prospect_id}/report` is called twice within 60 minutes with no intervening OCR or score update, the second call SHALL return `from_cache: true` and the identical `report_text` as the first call.

**Validates: Requirements 9.4**

---

### Property 8: Report cache invalidation on data update

*For any* prospect that has a cached report, if a new `OCRResult` or a new `Score` is linked to that prospect, the next call to `GET /dashboard/prospects/{prospect_id}/report` SHALL return `from_cache: false` and a freshly generated (or structured fallback) report.

**Validates: Requirements 9.5**

---

### Property 9: KPI classification counts consistency

*For any* DB state, the sum of `by_classification["Eligible"]`, `by_classification["Conditionally Eligible"]`, and `by_classification["Not Eligible"]` returned by `GET /dashboard/kpis` SHALL equal the total number of Prospect records that have at least one associated Score record.

**Validates: Requirements 8.1**

---

### Property 10: Pagination slice correctness and invalid parameter rejection

*For any* DB state with `N` prospect records and any valid `(page, page_size)` pair where `page ≥ 1` and `1 ≤ page_size ≤ 100`, the `data` array returned by `GET /dashboard/prospects` SHALL contain exactly `min(page_size, max(0, N - (page-1)*page_size))` records ordered by `created_at` descending, and `total_count` SHALL equal `N`.

*For any* request where `page` or `page_size` is missing, non-integer, less than 1, or `page_size` exceeds 100, the API SHALL return HTTP 422.

**Validates: Requirements 8.5, 8.6**

---

### Property 11: LexiFinance log completeness

*For any* call to `POST /advisor/lexifinance` that returns HTTP 200 (whether via LLM or fallback), a `LexiFinanceLog` record SHALL exist in the DB with matching `term`, `language`, `used_fallback` boolean, and a strictly positive `response_latency_ms`.

**Validates: Requirements 5.7**

---

### Property 12: Coaching advice items validity

*For any* valid prospect, a successful call to `POST /advisor/coach` SHALL return an `advice_items` array containing between 2 and 4 objects (inclusive), where no two objects share the same `title` value.

**Validates: Requirements 7.1, 7.2**

---

### Property 13: DB transaction atomicity on write failure

*For any* DB write operation that raises an exception mid-transaction, the API SHALL roll back the entire transaction such that no partial records remain in the DB, and SHALL return HTTP 500.

**Validates: Requirements 10.5**

---

### Property 14: Required environment variable validation

*For any* subset of the required environment variables (`ANTHROPIC_API_KEY`, `DATABASE_URL`, `OCR_ENGINE`, `ENVIRONMENT`) that is missing at startup, the API process SHALL exit with a non-zero exit code before binding to any port.

**Validates: Requirements 11.1**

---

### Property 15: CORS headers on all endpoints

*For any* HTTP request to any API endpoint, the response SHALL include the `Access-Control-Allow-Origin: *` header.

**Validates: Requirements 11.5**

---

### Property 16: Structured JSON exception logging

*For any* unhandled exception raised during request processing, the log output SHALL be a valid single-line JSON object containing at minimum the fields `timestamp` (ISO 8601), `level` (`"ERROR"`), `message`, `path`, and `trace`.

**Validates: Requirements 11.6**

---

### Property 17: Generated report word count

*For any* prospect for which the LLM generates a report (no cache hit), the `report_text` SHALL contain between 150 and 300 words (inclusive).

**Validates: Requirements 9.3**

---

### Property 18: Invalid language rejection in LexiFinance

*For any* string value for the `language` field that is not `"FR"` or `"Pidgin"`, `POST /advisor/lexifinance` SHALL return HTTP 422 without invoking the LLM.

**Validates: Requirements 5.5**

---

## Error Handling

### LLM Failures

All LLM calls are wrapped in `tenacity` with 3 retries and exponential backoff. On exhaustion:
- **ProspectBot**: returns a hardcoded fallback message in the current session language; session remains active
- **LexiFinance**: returns hardcoded fallback explanations with `fallback: true`; logs term + language + error
- **CoachMboa**: returns 2 hardcoded fallback advice items appropriate to `activity_type`; logs prospect_id + error
- **Report generation**: returns a structured fallback assembled from stored fields; logs prospect_id + error

### OCR Failures

- File validation (size, MIME type) happens before the OCR engine is invoked — returns HTTP 400
- Engine exception or 30s timeout → HTTP 422, session remains active, error logged with session_id
- Low-confidence fields (< 0.6) → HTTP 200 with `warnings` array; OCR result is still stored

### Database Failures

- Write failure → full transaction rollback, HTTP 500, structured log with endpoint + entity + error
- Startup unreachable (3 retries × 1s) → fatal log, process exits with code 1
- Migration failure at startup → process exits with code 1

### Validation Failures

FastAPI + Pydantic handle all request validation automatically. Custom validators are added for:
- `session_id` existence and 24h expiry check (dependency injection)
- `prospect_id` existence check (dependency injection)
- `page` / `page_size` range validation (Query parameter validators)

### Global Exception Handler

A FastAPI middleware catches all unhandled exceptions and emits a single-line JSON log:
```json
{
  "timestamp": "2025-01-01T12:00:00Z",
  "level": "ERROR",
  "message": "...",
  "path": "/chat/message",
  "trace": "..."
}
```
Returns HTTP 500 to the client.

---

## Testing Strategy

### Dual Testing Approach

The testing strategy combines **unit/example-based tests** for specific behaviors and **property-based tests** for universal correctness guarantees.

### Property-Based Testing

The project uses **[Hypothesis](https://hypothesis.readthedocs.io/)** (Python's standard PBT library) for property-based tests.

Each property test runs a minimum of **100 iterations** and is tagged with a comment referencing the design property:

```python
# Feature: finamboa-backend, Property 5: Credit score weight invariant (full and partial)
@given(
    income_range=st.sampled_from(INCOME_RANGES),
    activity_type=st.sampled_from(ACTIVITY_TYPES),
    fields_answered=st.integers(min_value=0, max_value=4),
    ocr_volume=st.one_of(st.none(), st.floats(min_value=0, max_value=10_000_000)),
)
@settings(max_examples=100)
def test_score_weight_invariant(income_range, activity_type, fields_answered, ocr_volume):
    result = compute_score(income_range, activity_type, fields_answered, ocr_volume)
    assert abs(sum(result.factor_weights.values()) - 1.0) < 1e-9
    assert 0 <= result.value <= 100
    if ocr_volume is None:
        assert result.partial_score is True
        assert result.factor_weights["transaction_volume"] == 0.0
```

Properties covered by PBT (pure functions / in-memory DB — no external I/O):

| Property | Test file | Notes |
|---|---|---|
| **P3** — whitespace rejection | `tests/test_chat.py` | Hypothesis generates whitespace strings |
| **P5** — score weight invariant | `tests/test_scoring.py` | Pure function, no I/O |
| **P6** — eligibility classification | `tests/test_classification.py` | Pure function, no I/O |
| **P9** — KPI counts consistency | `tests/test_dashboard.py` | In-memory SQLite fixture |
| **P10** — pagination correctness | `tests/test_dashboard.py` | In-memory SQLite fixture |
| **P12** — coaching advice validity | `tests/test_advisor.py` | Mocked LLM |
| **P13** — DB transaction atomicity | `tests/test_db.py` | Mocked DB write failure |
| **P14** — env var validation | `tests/test_config.py` | Process spawn with missing vars |
| **P15** — CORS headers | `tests/test_cors.py` | All endpoints |
| **P16** — structured JSON logging | `tests/test_logging.py` | Triggered unhandled exception |
| **P17** — report word count | `tests/test_reports.py` | Mocked LLM, word count assertion |
| **P18** — invalid language rejection | `tests/test_advisor.py` | Hypothesis generates non-FR/Pidgin strings |

Properties tested via integration tests (require DB state, not pure functions):

| Property | Test file | Notes |
|---|---|---|
| **P1** — session isolation | `tests/test_chat.py` | Two sessions, assert disjoint histories |
| **P2** — message persistence + ordering | `tests/test_chat.py` | N messages, assert history ordered |
| **P4** — OCR round-trip | `tests/test_ocr.py` | Mocked OCR engine |
| **P7** — report cache freshness | `tests/test_reports.py` | Two calls within 60 min |
| **P8** — report cache invalidation | `tests/test_reports.py` | OCR/score update between calls |
| **P11** — LexiFinance log completeness | `tests/test_advisor.py` | Assert DB record after each call |

### Unit / Example-Based Tests

Unit tests cover:
- Session creation and 24h expiry logic
- Message persistence and ordering
- OCR field extraction with mocked engine responses
- LLM fallback paths (mocked `LLMServiceError`)
- Report cache hit / miss logic
- HTTP 404 / 422 / 400 error responses for all endpoints
- Startup configuration validation (missing env vars)
- Health check with reachable and unreachable DB

### Integration Tests

Integration tests (using `pytest-asyncio` + `httpx.AsyncClient` against a real SQLite in-memory DB):
- Full ProspectBot qualification flow (4 fields in ≤5 turns)
- Upload → OCR → score recomputation pipeline
- Dashboard KPI endpoint with seeded data
- Paginated prospect list with various page/page_size combinations

### Test Configuration

```
pytest.ini
[pytest]
asyncio_mode = auto
```

Run tests with:
```bash
pytest --tb=short -q
```

Property tests specifically:
```bash
pytest tests/test_scoring.py tests/test_classification.py tests/test_pagination.py -v
```
