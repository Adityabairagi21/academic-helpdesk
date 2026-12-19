# 3. Database design

31 tables from the brief plus three: `query_attachments`, `login_attempts` and `student_roster`
(roll number and email from the optional CSV, added in Phase 1 for gap G2).
All tables have `id`, and `created_at`/`updated_at` unless append-only. Charset `utf8mb4`.
Diagrams show key columns; small tables appear as boxes without columns.

## 3.1 People and organisation

```mermaid
erDiagram
  DEPARTMENTS ||--o{ STUDENT_PROFILES : "has students"
  DEPARTMENTS ||--o{ STAFF_PROFILES : employs
  DEPARTMENTS |o--o{ QUERY_CATEGORIES : handles
  USERS ||--o| STUDENT_PROFILES : has
  USERS ||--o| STAFF_PROFILES : has
  USERS |o--o{ LOGIN_ATTEMPTS : makes
  QUERY_CATEGORIES ||--o{ FAQS : groups
  USERS {
    bigint id PK
    string email UK
    string role
    string registration_status
    bool is_active
    bigint reviewed_by FK
    string rejection_reason
  }
  STUDENT_PROFILES {
    bigint user_id FK,UK
    bigint department_id FK
    string roll_number UK
    string course
    string branch
    int year
    string section
    string mobile
  }
  STAFF_PROFILES {
    bigint user_id FK,UK
    bigint department_id FK
    string employee_code UK
    string designation
  }
  DEPARTMENTS {
    bigint id PK
    string code UK
    string name UK
    bool is_active
  }
  QUERY_CATEGORIES {
    bigint id PK
    string name UK
    bigint department_id FK
    bool is_active
  }
  FAQS {
    bigint id PK
    bigint category_id FK
    string question
    text answer
    string keywords
    bool is_active
  }
```

## 3.2 Knowledge base

```mermaid
erDiagram
  KNOWLEDGE_DOCUMENTS ||--|{ DOCUMENT_VERSIONS : "has versions"
  KNOWLEDGE_DOCUMENTS |o--o| DOCUMENT_VERSIONS : "current version"
  KNOWLEDGE_DOCUMENTS ||--o{ DOCUMENT_ACCESS_POLICIES : "readable under"
  DEPARTMENTS |o--o{ DOCUMENT_ACCESS_POLICIES : scopes
  DOCUMENT_VERSIONS ||--o{ DOCUMENT_CHUNKS : "split into"
  DOCUMENT_VERSIONS ||--o{ DOCUMENT_PROCESSING_JOBS : "processed by"
  KNOWLEDGE_DOCUMENTS {
    bigint id PK
    string title
    bigint category_id FK
    bigint department_id FK
    bigint current_version_id FK
    bool is_active
  }
  DOCUMENT_VERSIONS {
    bigint id PK
    bigint document_id FK
    int version_no
    string checksum_sha256
    string storage_key UK
    string status
    date effective_from
    date effective_to
    bigint uploaded_by FK
  }
  DOCUMENT_ACCESS_POLICIES {
    bigint id PK
    bigint document_id FK
    string audience
    bigint department_id FK
  }
  DOCUMENT_CHUNKS {
    bigint id PK
    bigint version_id FK
    int chunk_index
    string vector_id UK
    int page_start
    int page_end
    string section
    text content
    int token_count
    string embedding_model
  }
  DOCUMENT_PROCESSING_JOBS {
    bigint id PK
    bigint version_id FK
    string status
    string stage
    int attempt
    text error
  }
```

## 3.3 Assistant

```mermaid
erDiagram
  USERS ||--o{ CHAT_SESSIONS : owns
  CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains
  CHAT_MESSAGES ||--o{ CHAT_MESSAGE_SOURCES : cites
  DOCUMENT_CHUNKS |o--o{ CHAT_MESSAGE_SOURCES : "quoted in"
  CHAT_MESSAGES ||--o| CHAT_ANSWER_FEEDBACK : rated
  CHAT_MESSAGES |o--o| HELPDESK_QUERIES : "converted to"
  LLM_MODEL_CONFIGURATIONS ||--o{ AI_PROCESSING_LOGS : used
  CHAT_MESSAGES {
    bigint id PK
    bigint session_id FK
    string role
    text content
    string rewritten_question
    string status
    string outcome
    int latency_ms
  }
  CHAT_MESSAGE_SOURCES {
    bigint id PK
    bigint message_id FK
    bigint chunk_id FK
    int citation_no
    string title_snapshot
    int version_snapshot
    string page_snapshot
    text excerpt_snapshot
    float rerank_score
  }
  LLM_MODEL_CONFIGURATIONS {
    bigint id PK
    string purpose
    string model_name
    float temperature
    int context_tokens
    int timeout_s
    bool is_active
  }
  AI_PROCESSING_LOGS {
    bigint id PK
    string purpose
    string related_type
    bigint related_id
    string status
    int prompt_tokens
    int output_tokens
    int latency_ms
    string error_code
  }
```

## 3.4 Helpdesk

```mermaid
erDiagram
  USERS ||--o{ HELPDESK_QUERIES : raises
  QUERY_CATEGORIES |o--o{ HELPDESK_QUERIES : classifies
  DEPARTMENTS |o--o{ HELPDESK_QUERIES : handles
  STAFF_PROFILES |o--o{ HELPDESK_QUERIES : "is assigned"
  HELPDESK_QUERIES ||--o{ QUERY_AI_ANALYSIS : analysed
  HELPDESK_QUERIES ||--o{ QUERY_MESSAGES : has
  HELPDESK_QUERIES ||--o{ QUERY_ATTACHMENTS : has
  QUERY_MESSAGES |o--o{ QUERY_ATTACHMENTS : carries
  HELPDESK_QUERIES ||--|{ QUERY_STATUS_HISTORY : logs
  HELPDESK_QUERIES ||--o{ QUERY_ASSIGNMENT_HISTORY : logs
  HELPDESK_QUERIES ||--o{ QUERY_SIMILARITY_MATCHES : resembles
  HELPDESK_QUERIES ||--o{ QUERY_RESPONSE_DRAFTS : drafted
  QUERY_RESPONSE_DRAFTS ||--o{ QUERY_DRAFT_SOURCES : cites
  QUERY_RESPONSE_DRAFTS |o--o| QUERY_MESSAGES : "posted as"
  HELPDESK_QUERIES ||--o| SERVICE_FEEDBACK : rated
  HELPDESK_QUERIES {
    bigint id PK
    string query_number UK
    string client_token UK
    bigint student_id FK
    string subject
    text description
    bigint category_id FK
    string priority
    bigint department_id FK
    bigint assigned_staff_id FK
    string status
    int lock_version
    datetime resolved_at
    datetime closed_at
  }
  QUERY_AI_ANALYSIS {
    bigint query_id FK
    bigint suggested_category_id FK
    string suggested_priority
    string sentiment
    string status
    json raw_output
    bigint corrected_by FK
  }
  QUERY_STATUS_HISTORY {
    bigint query_id FK
    string from_status
    string to_status
    bigint changed_by FK
    string remarks
    datetime created_at
  }
  QUERY_ASSIGNMENT_HISTORY {
    bigint query_id FK
    string action
    bigint from_department_id FK
    bigint to_department_id FK
    bigint from_staff_id FK
    bigint to_staff_id FK
    bigint changed_by FK
    string reason
  }
  QUERY_RESPONSE_DRAFTS {
    bigint query_id FK
    text generated_text
    text edited_text
    string status
    bigint reviewed_by FK
  }
```

## 3.5 Communication, audit and settings

```mermaid
erDiagram
  USERS ||--o{ ANNOUNCEMENTS : publishes
  DEPARTMENTS |o--o{ ANNOUNCEMENTS : targets
  USERS ||--o{ NOTIFICATIONS : receives
  NOTIFICATIONS ||--o{ NOTIFICATION_DELIVERY_LOGS : attempts
  USERS |o--o{ AUDIT_LOGS : acts
  USERS |o--o{ SYSTEM_SETTINGS : edits
  NOTIFICATIONS {
    bigint id PK
    bigint recipient_id FK
    string event
    string dedupe_key UK
    string title
    string link
    datetime read_at
  }
  NOTIFICATION_DELIVERY_LOGS {
    bigint notification_id FK
    string channel
    string status
    int attempt
    string error
  }
  AUDIT_LOGS {
    bigint id PK
    bigint actor_id FK
    string actor_label
    string action
    string object_type
    bigint object_id
    json changes
    string ip
    string request_id
  }
  SYSTEM_SETTINGS {
    string setting_key UK
    json value
    string value_type
  }
```

## 3.6 Relationships that matter

- **Document and current version.** `current_version_id` is the single switch that decides what can be retrieved. It
  moves only after the new version is fully indexed and verified, so a failed replacement leaves the old one serving.
- **Source snapshots.** `chat_message_sources` and `query_draft_sources` copy title, version, page and excerpt. An old
  answer still shows what it was based on after the document changes.
- **One analysis per query.** `query_ai_analysis` holds one row per query and is also its job queue.
- **Analysis vs query.** AI output lives in `query_ai_analysis`; the values in force live on the query. Corrections
  therefore never erase the original suggestion, which also gives a measurable AI accuracy rate.
- **Two histories.** Status and assignment are separate append-only tables written in the same transaction as the change.
- **Configurable model.** One model by default; `purpose` allows per-task settings such as temperature.

## 3.7 Integrity

| Rule | Mechanism |
|---|---|
| Nothing historical disappears | Foreign keys use `PROTECT`; departments, users, categories and documents are deactivated, not deleted |
| Audit and history are append-only | Model layer blocks update/delete, and the production database user has no `UPDATE`/`DELETE` grant on those tables |
| Valid role, status, priority, rating 1-5, year, effective dates | `CHECK` constraints |
| One version number per document | Unique `(document_id, version_no)` |
| One chunk per position and model | Unique `(version_id, chunk_index, embedding_model)` |
| No double submission | Unique `client_token` per submitted form |
| No lost updates | Row lock in the workflow service plus `lock_version` check |
| Assigned staff belongs to the query's department | Checked in the workflow service (spans tables, so not a `CHECK`) |

## 3.8 Main indexes

| Table | Index | Used by |
|---|---|---|
| helpdesk_queries | `(assigned_staff_id, status, created_at)` | Staff queue |
| helpdesk_queries | `(student_id, created_at)` | Student list |
| helpdesk_queries | `(department_id, status, created_at)`, `(status, created_at)`, `(category_id, created_at)` | Admin filters, analytics |
| document_chunks | `FULLTEXT(content)` | Keyword retrieval |
| notifications | `(recipient_id, read_at, created_at)` | Unread badge |
| chat_messages | `(session_id, id)`, `(outcome, created_at)` | Chat, RAG monitoring |
| audit_logs | `(object_type, object_id)`, `(actor_id, created_at)` | Audit search |
| login_attempts | `(identifier_hash, created_at)`, `(ip, created_at)` | Throttling |
