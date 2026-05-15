# Requirements Document

## Introduction

FinaMboa is a multi-agent AI platform targeting African financial institutions (banks, microfinances, insurances) in Cameroon. The backend is a Python FastAPI application that powers three AI agents — ProspectBot, FinAdvisor, and InsightManager — through a simulated WhatsApp chat interface. The MVP must be deliverable within 48 hours and deployable on Railway, using Claude Sonnet as the LLM, Tesseract/GPT Vision for OCR, and SQLite or Supabase as the database.

This document covers requirements for the FastAPI backend only. Real WhatsApp Business API integration, live Mobile Money API connections, multitenancy, and custom model training are out of scope for the MVP.

---

## Glossary

- **API**: The FinaMboa FastAPI backend application.
- **ProspectBot**: The AI agent responsible for qualifying new prospects via simulated WhatsApp chat.
- **FinAdvisor**: The AI agent serving existing or newly qualified clients with scoring, coaching, and financial education.
- **InsightManager**: The backend service powering the institution staff dashboard with KPIs and prospect reports.
- **LLM**: Large Language Model — Claude claude-sonnet-4-20250514 via the Anthropic API.
- **OCR_Engine**: The optical character recognition component (Tesseract OCR or GPT Vision) that extracts data from Mobile Money screenshots.
- **Prospect**: A potential client who has not yet been approved for a financial product.
- **Session**: A stateful conversation context associated with a single simulated WhatsApp chat thread. A Session is considered expired after 24 hours of inactivity.
- **Score**: A numeric value between 0 and 100 representing a prospect's preliminary credit eligibility.
- **MoMo_Screenshot**: A Mobile Money transaction screenshot uploaded by a prospect during qualification.
- **XAF**: Central African CFA franc, the currency used in Cameroon.
- **LexiFinance**: The financial education sub-feature of FinAdvisor that explains financial jargon in French or Cameroonian Pidgin.
- **SmartScorer**: The credit eligibility sub-feature of FinAdvisor that displays and interprets a prospect's Score.
- **CoachMboa**: The spending advice sub-feature of FinAdvisor.
- **Dashboard**: The web-based interface used by institution staff (directors, agents, risk managers) powered by InsightManager.
- **KPI**: Key Performance Indicator displayed on the Dashboard.
- **DB**: The database layer — SQLite for local demo or Supabase for cloud deployment.
- **Eligibility Classification**: One of three values assigned based on Score — "Eligible" (70–100), "Conditionally Eligible" (40–69), or "Not Eligible" (0–39).

---

## Requirements

### Requirement 1: Simulated WhatsApp Chat Session Management

**User Story:** As a prospect, I want to start a chat session and receive responses from the AI agent, so that I can interact with the financial institution through a familiar messaging interface.

#### Acceptance Criteria

1. THE API SHALL expose a `POST /chat/session` endpoint that creates a new Session and returns a unique `session_id` as a UUID string.
2. WHEN a `POST /chat/message` request is received with a valid `session_id` and a non-empty user message of at most 1,000 characters, THE API SHALL return an AI-generated response within 10 seconds.
3. WHEN a `POST /chat/message` request is received with a `session_id` that does not exist in the DB or belongs to a Session inactive for more than 24 hours, THE API SHALL return an HTTP 404 response with a JSON body containing a `detail` field describing the error.
4. WHEN a message is sent or received, THE API SHALL persist the message with its `role` (user or assistant), `content`, and `created_at` timestamp to the DB before returning the response.
5. WHEN a `GET /chat/session/{session_id}/history` request is received for a valid Session, THE API SHALL return the complete list of messages for that Session ordered by `created_at` ascending.
6. WHEN a `POST /chat/message` request is received with an empty or whitespace-only message body, THE API SHALL return an HTTP 422 response without invoking the LLM.
7. THE API SHALL maintain independent state per Session such that messages sent in one Session are never returned in the history of a different Session.

---

### Requirement 2: ProspectBot — Multilingual Qualification Flow

**User Story:** As a prospect, I want to be greeted and guided through qualification questions in my preferred language (French, English, or Cameroonian Pidgin), so that I can provide my information comfortably.

#### Acceptance Criteria

1. WHEN a new Session is created, THE ProspectBot SHALL send an opening greeting message in French as the first assistant message in the Session history.
2. WHEN a prospect's message contains an explicit language preference keyword ("English", "Anglais", "Pidgin", or "Français"), THE ProspectBot SHALL set the Session language to the corresponding value and use that language for all subsequent assistant messages in the Session.
3. THE ProspectBot SHALL collect the following four fields through at most 5 conversational turns: full name, activity type (one of: commerçant, gestionnaire de tontine, agriculteur, artisan, salarié informel, autre), monthly income range (in XAF brackets), and financial product interest (one of: crédit, épargne, assurance, autre).
4. WHEN all four qualification fields have been collected, THE ProspectBot SHALL store a Prospect record in the DB containing: `name`, `activity_type`, `income_range`, `product_interest`, `language`, and `session_id`.
5. THE ProspectBot SHALL use the LLM to determine whether all four required fields are present in the conversation history before marking qualification as complete; the LLM prompt SHALL explicitly list the four required fields.
6. IF the LLM API call fails, THEN THE ProspectBot SHALL return a hardcoded fallback message in the current Session language (one per supported language: FR, EN, Pidgin) and log the error with the `session_id` and timestamp, without setting the Session to an error state.

---

### Requirement 3: ProspectBot — Mobile Money Screenshot Upload and OCR

**User Story:** As a prospect, I want to upload a Mobile Money screenshot so that the system can automatically extract my transaction data without manual entry.

#### Acceptance Criteria

1. THE API SHALL expose a `POST /chat/session/{session_id}/upload` endpoint that accepts a multipart form upload of a single image file with MIME type `image/jpeg` or `image/png` and a maximum size of 5 MB.
2. WHEN a valid image is uploaded to a valid Session, THE OCR_Engine SHALL attempt to extract the following fields within 30 seconds: transaction amount (numeric, in XAF), transaction date (ISO 8601), sender identifier, receiver identifier, and transaction type (e.g., "envoi", "réception", "paiement").
3. WHEN OCR extraction assigns a confidence score below 0.6 to any required field, THE API SHALL include a `warnings` array in the response listing each low-confidence field by name with its extracted value and confidence score.
4. WHEN OCR extraction completes without engine failure, THE API SHALL store an OCR_Result record in the DB linked to the Session's Prospect record, containing all extracted fields and their confidence scores.
5. IF the uploaded file exceeds 5 MB or has a MIME type other than `image/jpeg` or `image/png`, THEN THE API SHALL return an HTTP 400 response with a JSON `detail` field naming the violated constraint, without invoking the OCR_Engine.
6. IF the `session_id` in the upload URL does not exist in the DB, THEN THE API SHALL return an HTTP 404 response without invoking the OCR_Engine.
7. IF the OCR_Engine raises an exception or times out after 30 seconds, THEN THE API SHALL return an HTTP 422 response, log the failure with the `session_id` and error details, and leave the Session active.
8. FOR ALL valid MoMo_Screenshots, the set of field values stored in the DB after OCR extraction SHALL equal the set of field values returned by a subsequent `GET /dashboard/prospects/{prospect_id}` call for the same prospect (round-trip consistency property).

---

### Requirement 4: ProspectBot — Preliminary Credit Scoring

**User Story:** As a financial institution agent, I want a preliminary credit score generated for each qualified prospect, so that I can prioritize follow-up actions.

#### Acceptance Criteria

1. WHEN a Prospect record is created (qualification complete), THE API SHALL compute a Score for that prospect within 5 seconds, regardless of whether OCR data is available.
2. THE API SHALL compute the Score as a weighted sum of the following factors, where the weights sum to 1.0: declared monthly income range (weight ≥ 0.30), transaction volume from OCR data if available (weight ≥ 0.25), activity type (weight ≥ 0.20), and number of qualification fields answered out of 4 (weight ≥ 0.10); the remaining weight may be allocated freely.
3. WHEN the Score is computed, THE API SHALL store a Score record in the DB containing: `prospect_id`, `value` (0–100 integer), `partial_score` (boolean), `factor_weights` (JSON object), and `computed_at` (UTC timestamp).
4. WHEN a `GET /prospects/{prospect_id}/score` request is received and a Score record exists, THE API SHALL return the `value`, `computed_at`, `partial_score` flag, and `factor_weights` object.
5. WHEN a `GET /prospects/{prospect_id}/score` request is received and no Score record exists for that prospect, THE API SHALL return an HTTP 404 response with a descriptive `detail` field.
6. IF OCR data is unavailable at scoring time, THEN THE API SHALL set `partial_score` to `true` and assign a weight of 0.0 to the transaction volume factor, redistributing its weight proportionally to the remaining factors.
7. WHEN a new OCR_Result is linked to a Prospect that already has a Score, THE API SHALL recompute the Score within 5 seconds, store the new Score record, and retain the previous Score record (preserving full score history up to 10 entries per prospect).

---

### Requirement 5: FinAdvisor — LexiFinance (Financial Jargon Explanation)

**User Story:** As a prospect or client, I want financial terms explained to me in simple French or Cameroonian Pidgin, so that I can understand the products being offered to me.

#### Acceptance Criteria

1. THE API SHALL expose a `POST /advisor/lexifinance` endpoint that accepts a JSON body with a `term` field (string, 1–200 characters) and a `language` field (one of: "FR", "Pidgin").
2. WHEN the `term` is one of the supported terms and `language` is "FR" or "Pidgin", THE LLM SHALL generate a plain-language explanation and THE API SHALL return it within 8 seconds.
3. THE API SHALL support at minimum the following terms: "taux débiteur", "taux d'intérêt", "garantie", "crédit", "épargne", "assurance", "microfinance".
4. WHEN the `language` field is "Pidgin", THE LLM prompt SHALL instruct the model to use Cameroonian Pidgin vocabulary; the response SHALL not contain formal French financial terminology without a Pidgin equivalent or paraphrase.
5. IF the `language` field is not "FR" or "Pidgin", THEN THE API SHALL return an HTTP 422 response with a `detail` field listing the accepted values, without invoking the LLM.
6. IF the LLM API call fails or times out, THEN THE API SHALL return a hardcoded fallback explanation covering all 7 supported terms in both languages, log the failure with the term, language, and error message, and include a `fallback: true` flag in the response.
7. THE API SHALL persist a LexiFinanceLog record to the DB for every request containing: `term`, `language`, `used_fallback` (boolean), and `response_latency_ms` (end-to-end latency from request receipt to response sent).

---

### Requirement 6: FinAdvisor — SmartScorer (Score Display and Interpretation)

**User Story:** As a prospect, I want to see my credit score and understand what it means, so that I know whether I am eligible for a financial product.

#### Acceptance Criteria

1. THE API SHALL expose a `GET /advisor/score/{prospect_id}` endpoint that returns the prospect's most recent Score `value`, `eligibility_classification`, a `interpretation` string, and a `recommendation` object (null if not Eligible).
2. WHEN the Score `value` is between 70 and 100 inclusive, THE API SHALL set `eligibility_classification` to "Eligible" and populate `recommendation` with a product name and a maximum credit amount in XAF (e.g., 200,000 XAF for scores 70–79, 350,000 XAF for 80–89, 500,000 XAF for 90–100).
3. WHEN the Score `value` is between 40 and 69 inclusive, THE API SHALL set `eligibility_classification` to "Conditionally Eligible" and include an `improvement_actions` array of 2–4 specific, actionable strings.
4. WHEN the Score `value` is between 0 and 39 inclusive, THE API SHALL set `eligibility_classification` to "Not Eligible" and include an `improvement_actions` array of 2–4 specific, actionable strings.
5. WHEN the `partial_score` flag on the Score record is `true`, THE API SHALL include a `partial_score_notice` string in the response stating that the score is based on incomplete data and may change after document submission.
6. THE API SHALL return the `interpretation` and `improvement_actions` strings in the language stored on the Prospect's Session record (FR, EN, or Pidgin).
7. IF no Score record exists for the given `prospect_id`, THEN THE API SHALL return an HTTP 404 response with a descriptive `detail` field.

---

### Requirement 7: FinAdvisor — CoachMboa (Basic Proactive Spending Advice)

**User Story:** As a qualified prospect, I want to receive basic spending advice based on my financial profile, so that I can improve my financial health.

#### Acceptance Criteria

1. THE API SHALL expose a `POST /advisor/coach` endpoint that accepts a JSON body with a `prospect_id` field and returns an `advice_items` array containing between 2 and 4 objects, each with a `title` (string) and `body` (string).
2. WHEN the endpoint is called for an existing prospect, THE LLM SHALL generate advice items that reference the prospect's `activity_type`, `income_range`, and Score `value` in the prompt; the generated items SHALL be distinct (no two items with identical `title` values).
3. THE API SHALL return `advice_items` in the language stored on the Prospect's Session record (FR, EN, or Pidgin).
4. IF the `prospect_id` does not correspond to an existing Prospect record, THEN THE API SHALL return an HTTP 422 response with a `detail` field, without invoking the LLM.
5. IF the LLM API call fails, THEN THE API SHALL return a set of 2 hardcoded fallback advice items appropriate to the prospect's `activity_type` and log the failure with `prospect_id` and error details.
6. WHEN the endpoint returns successfully, THE API SHALL store a CoachingAdvice record in the DB containing `prospect_id`, `advice_items` (JSON), `language`, and `created_at`.

---

### Requirement 8: InsightManager — KPI Dashboard Data

**User Story:** As an institution director or risk manager, I want to view key performance indicators on a dashboard, so that I can monitor prospect pipeline health.

#### Acceptance Criteria

1. THE API SHALL expose a `GET /dashboard/kpis` endpoint that returns a JSON object with the following fields: `total_prospects` (integer), `by_classification` (object with keys "Eligible", "Conditionally Eligible", "Not Eligible" and integer values), `average_score` (float rounded to 2 decimal places, null if no scored prospects exist), and `new_last_24h` (integer count of Prospect records with `created_at` within the last 24 hours).
2. WHEN the `GET /dashboard/kpis` endpoint is called, THE API SHALL compute all KPI values from a single DB query pass against the current state of the DB, without requiring any prior cache warm-up.
3. THE API SHALL return the KPI response within 3 seconds when the DB contains up to 1,000 Prospect records.
4. THE API SHALL expose a `GET /dashboard/prospects` endpoint that returns a paginated JSON response with a `data` array of prospect summaries, each containing: `prospect_id`, `name`, `activity_type`, `score` (integer or null), `eligibility_classification` (string or null), `created_at` (ISO 8601).
5. WHEN the `GET /dashboard/prospects` endpoint is called with `page` (1-indexed integer) and `page_size` (integer, 1–100) query parameters, THE API SHALL return the correct slice of records ordered by `created_at` descending and include `total_count` and `total_pages` in the response envelope.
6. WHEN `page` or `page_size` is missing, non-integer, or out of range, THE API SHALL return an HTTP 422 response with a `detail` field describing the invalid parameter.

---

### Requirement 9: InsightManager — Prospect Detail and Auto-Generated Report

**User Story:** As an institution agent, I want to view a prospect's full profile and read an auto-generated summary report, so that I can make an informed decision about their application.

#### Acceptance Criteria

1. THE API SHALL expose a `GET /dashboard/prospects/{prospect_id}` endpoint that returns a JSON object containing: `personal_info` (name, activity_type, income_range, product_interest, language), `qualification_answers` (raw field values), `ocr_fields` (extracted OCR data or null), `score` (value, partial_score, factor_weights, computed_at, or null), `eligibility_classification` (string or null), and `coaching_advice` (most recent CoachingAdvice items or empty array).
2. THE API SHALL expose a `GET /dashboard/prospects/{prospect_id}/report` endpoint that returns a JSON object with `report_text` (string), `generated_at` (ISO 8601), and `from_cache` (boolean).
3. WHEN the report endpoint is called and no cached report exists or the cached report is older than 60 minutes, THE LLM SHALL generate a summary of 150–300 words in French covering: prospect profile summary, score value and rationale, and recommended next action for the institution agent.
4. WHEN the report endpoint is called and a Report record exists in the DB with `generated_at` within the last 60 minutes, THE API SHALL return the cached `report_text` with `from_cache: true` without invoking the LLM.
5. WHEN a Prospect record is updated (new OCR data or recomputed Score), THE API SHALL invalidate any cached Report for that prospect by deleting the Report record from the DB.
6. IF the `prospect_id` does not exist in the DB, THEN THE API SHALL return an HTTP 404 response with a descriptive `detail` field for both the detail and report endpoints.
7. IF the LLM API call fails during report generation, THEN THE API SHALL return a structured fallback report assembled from the prospect's stored fields (name, activity_type, score value, eligibility_classification) with `from_cache: false`, and log the failure with `prospect_id` and error details.

---

### Requirement 10: Data Persistence and Database Layer

**User Story:** As a developer, I want all prospect data, sessions, scores, and reports persisted reliably, so that the system survives restarts and supports the dashboard.

#### Acceptance Criteria

1. THE DB SHALL store the following entities with their relationships: Session (has many Messages, has one Prospect), Message (belongs to Session), Prospect (belongs to Session, has one OCR_Result, has many Scores, has many CoachingAdvice, has one Report), LexiFinanceLog (standalone).
2. THE API SHALL use SQLite as the default DB when the `DATABASE_URL` environment variable is unset or set to a `sqlite://` URI, and SHALL use PostgreSQL (Supabase) when `DATABASE_URL` is set to a `postgresql://` URI, with no code changes required between the two modes.
3. WHEN the API process starts, THE API SHALL apply all pending Alembic migrations before the HTTP server begins accepting requests; if migration fails, the process SHALL exit with a non-zero code.
4. THE API SHALL use SQLAlchemy ORM for all DB read and write operations; raw SQL strings SHALL not appear in application code.
5. IF a DB write operation fails, THEN THE API SHALL roll back the entire transaction, return an HTTP 500 response with a `detail` field, and log the error with full context (endpoint, entity type, error message); no partial records SHALL remain in the DB after a failed write.
6. IF the DB is unreachable at startup (after 3 connection retry attempts with 1-second intervals), THEN THE API SHALL log a fatal error and exit with a non-zero code rather than starting in a degraded state.

---

### Requirement 11: API Configuration and Deployment

**User Story:** As a developer, I want the backend to be configurable via environment variables and deployable on Railway, so that I can move from local development to production without code changes.

#### Acceptance Criteria

1. THE API SHALL read the following configuration values exclusively from environment variables: `ANTHROPIC_API_KEY`, `DATABASE_URL`, `OCR_ENGINE` (one of: "tesseract", "gpt-vision"), and `ENVIRONMENT` (one of: "development", "production"); if any required variable is absent at startup, THE API SHALL log a descriptive error and exit with a non-zero code before binding to any port.
2. THE API SHALL expose a `GET /health` endpoint that returns HTTP 200 with `{"status": "ok"}` when the service is running and the DB is reachable.
3. WHEN the `GET /health` endpoint is called and the DB is unreachable, THE API SHALL return HTTP 503 with `{"status": "degraded", "reason": "db_unavailable"}` within 2 seconds.
4. THE API SHALL include a `Dockerfile` using a Python 3.11 slim base image and a `railway.toml` (or `Procfile`) that start the application with `uvicorn`; a `docker build` followed by `docker run` SHALL produce a running API without additional configuration beyond environment variables.
5. THE API SHALL include `Access-Control-Allow-Origin: *` and appropriate `Access-Control-Allow-Methods` and `Access-Control-Allow-Headers` response headers on all endpoints during the MVP demo phase.
6. THE API SHALL log all unhandled exceptions to stdout as a single-line JSON object containing at minimum: `timestamp` (ISO 8601), `level` ("ERROR"), `message` (exception message), `path` (request path), and `trace` (full stack trace as a string).
7. WHEN the API starts successfully, THE API SHALL log a startup message to stdout confirming the `ENVIRONMENT` value, the DB backend in use (sqlite or postgresql), and the OCR engine selected.
