# 5. API specification

Base `/api/v1/`. JSON, session cookie + CSRF token. Roles: **P** public, **S** student, **T** staff, **A** admin.
Object-level rules from document 4 apply on top of the role.

**Conventions**

- Lists: `?page`, `?page_size` (max 100), `?ordering`, `?search`, plus named filters.
- Errors: `{"error": {"code", "message", "fields", "request_id"}}`. Never a stack trace or file path.
- `400` validation, `401` signed out, `403` role, `404` missing or out of scope, `409` invalid transition or stale
  `lock_version`, `413`/`415` file, `429` throttled, `503` AI unavailable.
- Asynchronous work returns `202` with a resource to poll.

## Authentication and profile

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | /auth/register | P | Student registration, Pending |
| POST | /auth/verify | P | Verify email: link token plus the registration password |
| POST | /auth/verify/request | P | New verification link; always the same response |
| POST | /auth/login | P | Throttled by account and IP; same message for any failure |
| POST | /auth/logout | S T A | |
| POST | /auth/password/change | S T A | Ends other sessions |
| POST | /auth/password/reset | P | Always the same response |
| POST | /auth/password/reset/confirm | P | Single-use, expiring token |
| GET PATCH | /me | S T A | Permitted fields only |

## Institution

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | /departments, /categories | S T A | Active only unless Admin |
| POST | /departments, /categories | A | |
| PATCH | /departments/{id}, /categories/{id} | A | Includes activate/deactivate |
| GET | /students | A | Filter course, branch, year, department, status |
| GET PATCH | /students/{id} | A | |
| POST | /students/{id}/approve, /students/{id}/reject | A | Reject needs a reason |
| POST | /students/bulk | A | Approve, reject, update year/section; per-row result |
| POST | /students/{id}/activate, /students/{id}/deactivate | A | |
| GET POST | /staff | A | Create sends a set-password link |
| GET PATCH | /staff/{id} | A | |
| POST | /staff/{id}/activate, /staff/{id}/deactivate | A | 409 while holding open queries |

## FAQs

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | /faqs, /faqs/{id} | S T A | Filter category, keyword |
| POST | /faqs | A | |
| PATCH | /faqs/{id} | A | Includes activate/deactivate |

## Knowledge base

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | /documents, /documents/{id} | S T A | Limited by access policy |
| POST | /documents/search | T A | Retrieval search, no generation; 202. Built in Phase 7, with the staff drafts that use it |
| GET | /documents/{id}/download | S T A | Current version; Admin may pass `version` |
| POST | /documents | A | Multipart; 202 and job |
| PATCH | /documents/{id} | A | Metadata, active flag |
| PUT | /documents/{id}/access-policies | A | Takes effect immediately |
| GET POST | /documents/{id}/versions | A | POST replaces; old version serves until ready |
| POST | /documents/{id}/versions/{no}/confirm, /discard, /reprocess | A | Confirm a file that was held for review; 202 |
| DELETE | /documents/{id}/index | A | Removes vectors, keeps history |
| GET | /processing-jobs, /processing-jobs/{id} | A | Stages and errors |
| POST | /processing-jobs/{id}/confirm | A | Clear a personal-data warning |
| POST | /processing-jobs/{id}/retry | A | Failed jobs only |

## Assistant

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET POST | /chat/sessions | S | |
| GET | /chat/sessions/{id} | S | Messages with sources |
| POST | /chat/sessions/{id}/messages | S | 202; throttled per user |
| GET | /chat/messages/{id} | S | Poll: stage, then answer and sources |
| PUT | /chat/messages/{id}/feedback | S | |
| POST | /chat/messages/{id}/query-draft | S | Editable subject and description; nothing is submitted |
| GET | /rag/sessions/{id} | A | Audited |
| GET | /rag/messages | A | Filter answered, unanswered, failed, rating |

## Helpdesk

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | /queries | S T A | Scoped; filter status, priority, category, department, staff, date |
| POST | /queries | S | Multipart with `client_token`; returns the query number |
| GET | /queries/{id} | S T A | Student version omits internal fields |
| GET POST | /queries/{id}/messages | S T | Admin may GET |
| GET | /queries/{id}/history | S T A | Status for all; assignment for T and A |
| GET | /attachments/{id} | S T A | Checked through the parent query |
| PATCH | /queries/{id}/classification | T A | Correct category, priority |
| POST | /queries/{id}/analysis/retry | A | |
| POST | /queries/{id}/assign | A | Department and/or staff |
| POST | /queries/{id}/forward | T | Department and reason |
| POST | /queries/{id}/start | T | Start or resume |
| POST | /queries/{id}/request-information | T | Message required |
| POST | /queries/{id}/resolve | T | Resolution required |
| POST | /queries/{id}/close | S A | Admin: Pending only, reason required |
| POST | /queries/{id}/reopen | S | Reason required |
| GET | /queries/{id}/similar | T A | Department-limited for staff |
| POST | /queries/{id}/drafts | T | 202; generate a suggestion |
| GET PATCH | /queries/{id}/drafts/{draft} | T | View with evidence, edit |
| POST | /queries/{id}/drafts/{draft}/post | T | Explicit approval; creates the reply |
| PUT | /queries/{id}/feedback | S | After resolution |

## Communication, reports, system

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | /announcements | S T A | Targeted |
| POST | /announcements | A | |
| PATCH | /announcements/{id} | A | |
| GET | /notifications | S T A | Filter unread |
| POST | /notifications/{id}/read, /notifications/read-all | S T A | |
| GET | /reports/overview, /reports/queries, /reports/documents, /reports/rag | A | Filter date, department, category, status |
| GET | /reports/my-work | T | |
| GET | /reports/{name}/export | T A | `?format=csv` or `xlsx`; cells starting with `= + - @` are escaped |
| GET | /audit-logs | A | |
| GET PATCH | /settings, /llm-configurations | A | Validated and audited |
| GET | /system/health | A | MySQL, Redis, Chroma, Ollama, queue depth |
