# 7. Roadmap and risks

## 7.1 Phases

Each phase ends with passing tests, a migration check, a permission review, a browser check at mobile, tablet and desktop
widths, and an updated `DEVELOPMENT_PROGRESS.md`.

| Phase | Scope | Done when |
|---|---|---|
| 0 Foundation | Docker stack, settings, custom user model, logging, health checks, CI, design system and base layouts | `docker compose up` gives a healthy stack; tests run on MySQL |
| 1 Accounts | Registration, approval, login, throttling, reset, roles, audit | Role and isolation tests pass |
| 2 Institution | Departments, categories, students, staff, FAQs, settings | Admin management complete, deactivation rules tested |
| 3 Helpdesk | Submission, attachments, workflow, messages, assignment, forwarding, feedback | Every allowed and forbidden transition tested. **Usable product without AI** |
| 4 Notifications | Events, email, announcements | Redis outage and recovery tested |
| 5 Knowledge base | Upload, versions, policies, ingestion, indexing | Replacement proven not to serve old text |
| 6 RAG | Retrieval, reranking, generation, validation, chat, conversion to query | Evaluation report against section 6.5 |
| 7 AI for helpdesk | Analysis, similarity, staff drafts | Malformed output and outage tests pass |
| 8 Analytics | Dashboards, filters, exports, RAG monitoring | Figures match hand-computed fixtures; query plans reviewed at 20,000 users |
| 9 Hardening | Security review, load test, failure drills, accessibility | Findings fixed or recorded |
| 10 Release | Production compose, TLS, backup and restore rehearsal, guides | Clean-machine install and restore succeed |

The helpdesk comes before the AI on purpose: the AI assigns, drafts for and converts into helpdesk queries, and the
institution keeps a working service if the AI is unavailable.

## 7.2 Capacity: the main risk

20,000 accounts is easy for Django and MySQL. Local LLM generation is the bottleneck. Planning arithmetic, **not measurements**:

| Scenario | Assumption | Questions per minute |
|---|---|---|
| Normal peak | 20% of users ask 2 questions a day = 8,000; 15% fall in the busiest hour = 1,200 | 20 |
| Exam or admission surge | 1,000 active at once, one question every 10 minutes | 100 |

One answer is roughly 3,500 tokens in and 250 out. A single 24 GB GPU with an 8B model might sustain 12-25 answers a
minute. So one GPU is marginal for a normal peak, and a surge needs about 4 to 9. Phase 6 replaces these guesses with a
benchmark on the real hardware.

Mitigations in the design: the evidence gate skips generation when there is no support, matching FAQs are shown before
asking, per-student limits, a bounded queue with an honest "busy" message, staff work on a separate queue, and several
Ollama hosts by configuration.

CPU-only production inference is not recommended for live chat.

## 7.3 Other risks

| Risk | Impact | Response |
|---|---|---|
| Docker, WSL2 not installed here | Blocks Phase 0 | Install first; needs administrator rights and probably a restart |
| 15.6 GB RAM and 6 GB GPU | Full stack is tight; slow answers in development | Small model, embeddings on CPU, models loaded only in workers. Laptop timings say nothing about production |
| No real institutional documents | Evaluation is not representative | Client supplies 30 or more before Phase 6 ends |
| Admin uploads a confidential file | Personal data becomes searchable | Pattern check, confirmation, restricted default policy, audit |
| Wrong answer treated as official | Reputational harm | Citations, abstention, effective dates, visible notice |
| Single application host | Outage stops everything | Accepted for version 1; state is in volumes so services can move to managed hosting |
| GPU hosting cost | Continuing cost for the client | Agree the budget before Phase 6 |
| Announcement to 20,000 people by email | Provider limits | In-app for all; email optional and rate-limited |
| Model or library changes | Behaviour shifts without warning | Pinned versions; evaluation re-run before any change |
