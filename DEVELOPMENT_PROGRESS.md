# Development progress

**Current state:** All ten phases are built and checked on one laptop (2026-12-19). Not yet installed on a real server; see "Before launch". The CI workflow is written but has never run, because there is no remote repository.

| Area | Status |
|---|---|
| Design documents (`docs/01` to `docs/07`) | Approved 2026-12-19 |
| Phase 0 Foundation | Complete locally |
| Phase 1 Accounts | Complete locally |
| Phase 2 Institution | Complete locally |
| Phase 3 Helpdesk | Complete locally |
| Phase 4 Notifications | Complete locally |
| Phase 5 Knowledge base | Complete locally |
| Phase 6 Assistant | Complete locally, one quality target missed (see below) |
| Phase 7 AI help for staff | Complete locally |
| Phase 8 Reports | Complete locally |
| Phase 9 Hardening | Complete locally, open security points listed |
| Phase 10 Release | Rehearsed locally, not deployed |

## Run it

1. Start Docker Desktop.
2. If `.env` is missing, copy `.env.example` to `.env` and replace each `change-me`.
3. Once per computer, download the embedding model and the reranker (4.6 GB), then the language model (2.5 GB):
   `docker compose run --rm models`
   `docker compose up -d --wait ollama && docker compose exec ollama ollama pull qwen3:4b-instruct-2507-q4_K_M`
4. `docker compose up -d --wait`, then open http://localhost:8080

| Task | Command |
|---|---|
| Tests (on MySQL) | `docker compose run --rm web pytest -p no:cacheprovider` |
| Example departments and accounts | `docker compose exec web python manage.py seed_dev` |
| First real admin | `docker compose exec web python manage.py createsuperuser` |
| Lint | `docker compose run --rm --no-deps web ruff check --no-cache .` |
| Migration check | `docker compose run --rm web python manage.py makemigrations --check --dry-run` |
| Recreate all vectors (Chroma lost, or new model) | `docker compose exec ai python manage.py rebuild_index` |
| Stop, keeping data | `docker compose stop` |

After changing `requirements/*.in`, recompile the `.txt` files with `uv pip compile --generate-hashes` inside a Linux container, then rebuild.

## Phase 0 results

- 15 tests pass on MySQL 8.4; lint and migration check clean.
- Home page checked at 360, 768 and 1440 px: no overflow, no console errors.
- Redis outage drill: pages and readiness stay up, worker reconnects.

**Fixed during checks:** readiness took 4.2 s with Redis down (slow DNS lookup), now about 1.2 s; Nginx returned 502 after the web container was recreated.

**Known limits**

- Production check warns about HSTS subdomains and preload. Decide once the domain is known.
- Chroma (Phase 5) and Ollama (Phase 6) are not in the stack yet.

## Phase 1 results

Built: registration, approval and rejection, bulk actions, roster CSV, login with throttling, password reset and change, profile, roles, audit log. Pages and the matching `/api/v1` endpoints.

- 83 tests pass on MySQL 8.4; lint and migration check clean.
- 11 pages checked at 360, 768 and 1440 px: no overflow, no console errors.
- Reset flow run end to end through Nginx; the token does not appear in web or Nginx logs.
- With Redis down, sign in and signed-in pages answer in under 0.1 s.

**Fixed during checks:** tests ran with development settings because the container variable overrode the test settings (this included Phase 0, now re-run); Nginx returned 404 for `/password/reset`; pages took 2 to 4 s with Redis down, so sessions moved to MySQL.

**Choices made:** a rejected student can correct the details and register again; course, name and roll number are editable by Admin only; login limits are in `config/settings/base.py`.

**Known limits**

- Registration says when an email or roll number is already used.
- If Redis is down, the password reset and resend-verification pages say emails are unavailable and ask the person to try again. All other emails are kept and sent later (Phase 4).
- Email goes to the worker log in development.

## Phase 2 results

Built: email verification at registration (approved by the user 2026-12-19), departments, query categories, staff accounts with an emailed invitation, FAQs with search, settings. Pages and the matching `/api/v1` endpoints.

- 119 tests pass on MySQL 8.4; lint and migration check clean.
- 21 pages checked at 360, 768 and 1440 px: no overflow, no unexpected console errors.
- Run end to end through Nginx: register, verify, approve, sign in; staff invitation to first sign in. Tokens do not appear in web or Nginx logs.

**Choices made**

- Verification needs the link and the registration password. Admin cannot approve before it. An unverified registration can be replaced by a new one, so it cannot block the real student.
- A department with active staff or active categories cannot be deactivated.
- FAQs in a deactivated category are hidden from students and staff.

## Phase 3 results

Built: query submission with attachments, the full status workflow, messages, automatic and manual assignment, forwarding, reopening, automatic closing, classification and service feedback. Pages and the matching `/api/v1` endpoints. The helpdesk is usable without AI.

- 254 tests pass on MySQL 8.4; lint and migration check clean. All 49 status pairs and every role, action and status combination are tested.
- List, detail and new-query pages checked for each role at 360, 768 and 1440 px: no overflow, no unexpected console errors.
- Run end to end through Nginx with five 4.9 MB files, including a double submission, forwarding, reopening and a Redis outage.

**Choices made**

- `apps/helpdesk/workflow.py` is the only code that changes a status or officer.
- Replies never fail on a stale page; every other change does, and the typed text stays on the page.
- A staff member or department with open queries cannot be deactivated, and that staff member cannot change department.
- When an Admin forwards, the assignment rule picks the officer. Forwarding never returns a query to the officer who sent it.
- Files are checked by content, limited to 5 of 5 MB each, and only served as downloads. They are not scanned for viruses (gap G9).
- A student can send 20 queries a day (`QUERY_LIMIT_PER_DAY`).

**Left for later phases**

- `/queries/{id}/similar`, `/drafts` and `/analysis/retry` belong to Phase 7.

## Phase 4 results

Built: in-app notifications with an unread count, email delivery with retries, announcements by audience and department. Pages and the matching `/api/v1` endpoints.

- 282 tests pass on MySQL 8.4; lint and migration check clean.
- Pages checked for each role at 360, 992 and 1440 px: no overflow, no console errors.
- Outage drill: two replies sent with Redis stopped were saved, and their emails went out 37 seconds after Redis returned.

**How it works:** each notification is written in the same transaction as the change that caused it, and the row is also the email queue. A task sends it at once; a sweep every minute picks up anything missed. An email is tried 6 times over about 15 hours, then marked failed.

**Choices made**

- Emails go out for replies, information requests, resolutions, staff assignments, reopened queries and queries closed by someone other than the student. Everything else is in-app only.
- Emails name the query but never quote messages. Links with tokens are made at sending time and not stored.
- Admins get one "registrations waiting" notice a day, not one per student.
- Announcements are in-app only, and their audience cannot change after publishing.

**Known limits:** if a worker stops between sending an email and recording it, that email can be sent twice. Real SMTP has not been tested, because no account has been supplied.

## Phase 5 results

Built: document upload (PDF, DOCX, TXT), versions with validity dates, readers by role and department, reading and splitting of files, indexing in ChromaDB with bge-m3, and the matching `/api/v1` endpoints.

- 344 tests pass on MySQL 8.4; lint and migration check clean.
- With the real model: the old version kept serving while the new one was processed, then only the new text was found.
- The worker was killed while indexing a 27-page file. After the job's lease ended, the next attempt finished it. The lease is 10 minutes; the test ended it by hand.
- Pages checked for each role at 360, 992 and 1440 px: no overflow, no unexpected console errors.

**How it works**

- `current_version` in MySQL decides what can be used. It moves only after the new vectors are stored and checked.
- Every read goes through `usable_versions(user)` in `apps/knowledge/selectors.py`: live version, valid today, not hidden, readable by this person. Phase 6 search must use it too.
- The job row in MySQL is the queue, so a Redis outage only delays processing. A job is tried 5 times, then marked failed.
- Only the `ai` service loads the models (it was called `documents` in this phase).

**Choices made**

- Files that seem to hold personal records (registered roll numbers, marks lists, many emails or mobile numbers, Aadhaar or PAN) wait until an Admin confirms them. This can miss things, so the upload page also says what not to upload.
- A version with a later start date waits, and the live one serves until then.
- Limits: 25 MB a file, 1,000 pages, 3,000 searchable parts. Scanned PDFs are refused, not indexed empty.
- Replaced text stays in MySQL for history but can never be found.

**Known limits:** only made-up handbooks were tested. Real institutional documents are needed to judge reading quality, especially multi-column pages and complex tables. `/documents/search` came in Phase 7.

**Technical decisions:** see `docs/01` sections 1.2 and 1.3, and `docs/02`. Docker data is stored in `D:\docker-data`.

## Phase 6 results

Built: the assistant for students (search by meaning and keyword, reranking, an evidence threshold, answers with sources, follow-up questions, Hinglish and Hindi), chat history, feedback, sending a question on to the helpdesk, and Admin review.

Measured on 80 made-up held-out questions about 12 made-up documents. Nothing was tuned on them. Run it again with `evaluation/README.md`.

| Measure | Target | Result |
|---|---|---|
| Right passage in the first five | 90% | 100% |
| Citation points to the right passage | 95% | 100% |
| Refuses when the documents have no answer | 95% | 100% |
| Passages shown that the person may not read, or old versions | 0 | 0 |
| Answers with a wrong or unsupported statement | 0 | **2 of 52: target missed** |
| Questions handled correctly | none set | 74 of 80 |
| Time for an English answer, typical and slowest 5% | none set | 5.5 s and 8.0 s |

The two wrong answers, both shown with sources:

- "What is the last bus on Saturday and when does the library close that day?" The answer said the library is closed on Saturday. The document says 10 am to 4 pm.
- Two documents give different gym fees. The answer named both, then called one "the primary source" without any basis. The automatic check passed this one; it was found by reading the answers.

The other four failures were refusals of questions that had an answer. So the assistant is usually right but not always, and every answer tells the student to check the source. A person from the college should judge answers on real documents before launch.

- Outage drill with Ollama, Chroma and Redis stopped in turn: pages stayed up, questions closed with a clear message in about a second, and answers returned by themselves within 30 seconds.
- Pages checked for each role at 360, 992 and 1440 px: no overflow, no console errors.

**Fixed during checks:** polling a finished answer that had sources returned a 500 error; an instruction hidden in a document was obeyed, so such sentences are now removed before the model reads them; Ollama kept old prompts in up to 8 GB of memory, which is now turned off.

## Phase 7 results

Built: a suggested category, priority and mood for each new query, similar earlier queries, suggested replies from documents, and document search for staff.

- On 30 made-up queries (`evaluate_triage`): category right for 27, priority for 28, mood for 28. The instructions were improved once using the same 30, so expect somewhat less on new queries.
- Queries that mention danger, such as ragging, threats or self-harm, are always urgent. This uses a word list, not the model, so it can miss unusual wording.
- A suggested reply took about 3 seconds. The student cannot see it before it is sent.
- The similarity limit (0.6) is a starting value. It needs real queries to set properly.

## Phase 8 results

Built: reports on queries, documents and the assistant with Excel and CSV download, My work for staff, and System status.

- 516 tests pass on MySQL 8.4; lint and migration check clean. This covers Phases 0 to 8.
- Pages checked for each role at 360, 992 and 1440 px: no overflow, no console errors.

## Phase 9 results

Measured with 20,000 students, 100,000 queries and 100,000 chats (`seed_load`, only in a `test_` database), on the development laptop.

- 200 people using the portal at once for about a minute: 62 requests a second, 95% of requests to each ordinary page under 0.1 s. This did not include questions to the assistant, which are answered one at a time for each `chat` worker.
- When all 200 signed in within 5 seconds, sign-in took up to 6 s.
- The Admin query list took 2.4 s and now takes 0.12 s. A report over a full year takes about 1 s.
- Accessibility: the axe WCAG 2.2 AA rules find nothing on 30 page and role combinations at 360 and 1440 px. Grey text had too little contrast and was darkened. Automatic rules find only part of the problems; nobody has tested with a screen reader.
- `pip-audit` finds nothing in the portal's packages.

**Open security points**

- `orjson` 3.13.0, used by the Chroma client in the AI workers, has four published weaknesses and no fixed version yet. Here it only handles our own vectors and Chroma's replies. Check for a new version before launch. `pip-audit` could not check the CPU build of `torch`.
- No outside security test has been done.
- Uploaded files are not scanned for viruses (gap G9).

## Phase 10 results

Built: `compose.prod.yaml`, HTTPS, a database account that cannot change history, backup and restore scripts, `docs/08-operations.md`, `docs/09-user-guide.md` and `README.md`.

- 519 tests pass on MySQL 8.4; lint and migration check clean.
- Rehearsed on the laptop: an empty production install over HTTPS with a self-signed certificate, Admin sign-in, document upload, a student's question and query.
- MySQL refused all four attempts by the portal's account to change or delete history.
- A backup was restored into a second empty install in 27 seconds. The query, chats and file were there, and the assistant answered after `rebuild_index`. Restoring onto a database with data was refused.

**Fixed during the rehearsal:** the production web container could not write its static files and did not start; the first answer after a start took 81 s and now takes 7 s, because the `chat` worker prepares the model first (about 80 s).

## Before launch

| Needed | From |
|---|---|
| At least 30 real documents, then a new evaluation judged by a person | College |
| A server with an NVIDIA GPU, a domain name and a TLS certificate | College |
| An SMTP account. Sending real email has never been tested | College |
| A decision on how long to keep student data and backups | College |
| A second look at the open security points in Phase 9 | Developer |
