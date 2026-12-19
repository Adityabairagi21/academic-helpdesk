# 1. Inspection and requirements review

Status: awaiting approval. No application code has been written.

## 1.1 What exists today

| Item | Finding |
|---|---|
| Project repository | None. This is a greenfield build at `D:\academic-helpdesk`. |
| Related code | `D:\knowrag-ai`: a separate, unfinished RAG project with no tests, README or git history. Not a base for this system; left untouched. |
| Python | 3.12.10 and 3.13 installed. Use 3.12. |
| MySQL | 8.0.46 installed, service running. Credentials not tested. |
| Docker, WSL2, Redis, Ollama | **Not installed.** |
| GPU / RAM / disk | RTX 4050 Laptop 6 GB, 15.6 GB RAM, 556 GB free on D: |
| Cached models | all-MiniLM-L6-v2, ms-marco-MiniLM-L6-v2 (neither suits the required chunk size, see C1) |

Docker/WSL2 is a prerequisite, not a convenience: Redis has no supported native Windows build and Celery
does not officially support Windows. Development would otherwise differ from production in exactly the
places that fail (queues, retries, file permissions).

## 1.2 Gaps in the specification

"Default" is what will be built unless the client says otherwise.

| # | Gap | Default |
|---|---|---|
| G1 | No one is named who assigns a query inside the receiving department. Only Admin, Staff and Student exist; there is no department head. | Auto-assign to the active staff member of that department with the fewest open queries. Admin assigns when the mapping is missing or ambiguous, or the department has no active staff. A system setting makes all assignment manual. |
| G2 | 20,000 registrations approved one by one is unworkable. | Bulk approve/reject with filters, plus an optional CSV roster: registrations matching roll number and email are marked "Roster match". Approval remains an Admin action. |
| G3 | Password reset needs email; no provider is named. | SMTP through environment variables. Console backend in development. In-app notifications are always on; email is a second channel. |
| G4 | Resolved queries stay open if the student never confirms. | Auto-close after 7 days, configurable, recorded in history as a system action. |
| G5 | No limit on reopening. | Reopen allowed for 14 days after closure, configurable; then submit a new query. |
| G6 | No attachment table in the 31 listed. | Add `query_attachments`. |
| G7 | Login throttling must survive a Redis outage. | Add `login_attempts` in MySQL. |
| G8 | No retention period for chats, queries, audit logs. | Keep everything; retention values are settings the client must decide. |
| G9 | Malware scanning not mentioned. | Not included (it needs ClamAV, which is outside the stack). Signature, size and structure checks only; files are always served as downloads. |
| G10 | Academic year rollover. | Admin bulk update of year and section. |
| G11 | Response-time targets (SLA) not mentioned. | Not built. Resolution time is reported; no escalation. |
| G12 | Interface language. | English interface. Hindi *questions* depend on evaluation (document 6). |

## 1.3 Requirements that conflict, and the resolution

| # | Conflict | Resolution |
|---|---|---|
| C1 | 450-650 token chunks vs common Sentence Transformers models. `all-MiniLM-L6-v2` reads only 256 tokens and many small models stop at 512. The rest of each chunk is **silently ignored**. `ms-marco-MiniLM` rerankers share a 512 limit between question and passage. | Candidate pair: `BAAI/bge-m3` with `BAAI/bge-reranker-v2-m3`, both long-input and multilingual. Compared against a 512-token pair using shorter chunks. A startup check refuses a chunk size above the model limit. |
| C2 | Validating answers vs streaming them. A streamed sentence has been read before it is checked. | No raw token streaming. The interface shows real stages (searching, checking evidence, writing, verifying), then the validated answer. |
| C3 | "Delete index records safely" vs "preserve source snapshots". | Vectors are deleted; versions, chunks and the cited excerpts in old chats are kept and labelled "no longer current". |
| C4 | Keyword retrieval is required but no search engine is in the stack. | MySQL `FULLTEXT` on chunk text. No new technology. |
| C5 | MySQL 8 is mandated; the 8.0 series reached end of life in April 2026. | Use **MySQL 8.4 LTS** in Docker. Still MySQL 8. |
| C6 | The vector store and MySQL cannot share a transaction. | MySQL is the authority on which version is live. Every retrieved chunk is re-checked there before use, so a late Chroma deletion cannot leak an old version. |
| C7 | "Never expose marks, attendance, balances" vs Admin can upload any document. | The assistant has no access to personal-record data. Upload runs a pattern check (many roll numbers, marks tables) and requires Admin confirmation before indexing. This reduces the risk; it does not remove it. |

## 1.4 Decisions needed from the client

1. Assignment rule (G1).
2. Whether a student roster can be supplied (G2).
3. Production GPU budget and expected peak use (document 7).
4. Whether Hindi is required at launch. If so, Hindi source documents and a Hindi-speaking reviewer are needed.
5. Retention periods and the privacy notice shown at registration. The institution should take its own legal advice on India's Digital Personal Data Protection Act.
6. Real documents (30 or more) for evaluation. Synthetic documents can test the code but cannot show answer quality on the institution's material.
7. SMTP account, domain name, TLS certificate, hosting provider.
