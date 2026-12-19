# 2. Architecture and deployment

## 2.1 Runtime view

```mermaid
flowchart LR
  B[Browser] -->|HTTPS| N[Nginx]
  N --> W[Gunicorn and Django]
  W --> M[(MySQL 8.4)]
  W --> R[(Redis)]
  BT[Celery beat] --> R
  R --> K[Celery workers: chat, analysis, documents, notifications]
  K --> M
  K --> C[(ChromaDB)]
  K -->|private network| O[Ollama host]
  W --> F[(Private files)]
  K --> F
```

Web processes never load ML models and never call Ollama. A question returns `202 Accepted` with a message
id and the browser polls for status. Consequences: slow inference cannot exhaust web workers, models are
loaded once per worker instead of once per web process, and the portal stays usable when the AI is down.

Each worker type has its own queue, so a 300-page upload does not delay a student's question.

## 2.2 Code structure

The structure in the brief is kept. Dependency direction is one-way:

```
templates / DRF views  ->  app services (use cases)  ->  models
                                   |
                                   v
                          services/ (llm, embeddings, retrieval, reranking,
                                     document_processing, query_classification, query_workflow)
```

- **Views** parse input, check permission, call a service, render.
- **App `services.py`** owns transactions and writes. **`selectors.py`** owns reads; every selector takes the
  acting user, so views have no unscoped way to read student or staff data.
- **`services/llm`, `embeddings`, `reranking`, `retrieval`, `document_processing`** import no Django models. They
  take and return dataclasses and can be tested without a database.
- `services/query_workflow` is the only code allowed to change a query's status.
- An import-boundary test in CI fails on circular or upward imports.
- No generic repository layer: Django querysets already fill that role, and wrapping them adds code without isolation.

Pages are Django templates. JSON endpoints (DRF) serve interactive parts. Both authenticate with the
Django session cookie plus CSRF; no JWT, because there is no third-party client. Bootstrap, Chart.js and Inter are
self-hosted so a strict Content-Security-Policy is possible.

## 2.3 Versions

| Component | Choice | Reason |
|---|---|---|
| Python | 3.12 | Broadest wheel support for the ML libraries |
| Django | 5.2 LTS | Security support to April 2028 |
| MySQL | 8.4 LTS | 8.0 is end of life |
| ChromaDB | Server mode, exact version pinned | Several workers need shared access; embedded mode is single-process |
| Others | Pinned with hashes at Phase 0 | Reproducible builds |

## 2.4 Failure behaviour

| Failure | Behaviour |
|---|---|
| Redis down | Login, browsing and query submission work. Work is recorded in MySQL first; a Celery beat sweep queues anything missed once Redis returns. The assistant shows "temporarily unavailable". |
| Ollama down | Queries stay Pending and can be assigned manually. Staff write manual replies. Chat offers helpdesk submission. |
| Chroma down | Assistant unavailable (no keyword-only answers, to keep evidence quality constant). FAQ and helpdesk work. |
| Worker killed mid-job | Late acknowledgement plus idempotent steps; the job resumes from its last recorded stage. |
| MySQL down | Service unavailable page; readiness check fails. |

Sessions are stored in MySQL only, so losing Redis neither signs anyone out nor slows signed-in pages.
(Changed in Phase 1 from `cached_db`, which added about 2 seconds per page during an outage.)

## 2.5 Deployment

```mermaid
flowchart TB
  I[Internet] -->|443| NG[Nginx]
  subgraph APP[Application host]
    NG --> WEB[web]
    WEB --> MY[(mysql volume)]
    WEB --> RD[(redis volume)]
    WEB --> MD[(media volume)]
    WK[workers and beat] --> RD
    WK --> MY
    WK --> MD
    WK --> CH[(chroma volume)]
  end
  subgraph GPU[Inference host, no public address]
    OL[Ollama]
  end
  WK -->|private network, firewall allow-list| OL
```

- Only Nginx publishes a port. Ollama has no built-in authentication, so network isolation is mandatory.
- Containers run as a non-root user. Secrets come from the environment; startup fails if one is missing in production.
- Health: `/health/live` (process) and `/health/ready` (MySQL, Redis status reported). AI health is separate, so an
  Ollama outage does not take the site out of rotation.
- Migrations run as a one-off release step, not on every container start.
- Logs are JSON with a request id that is passed into Celery tasks. Passwords, tokens and message bodies are not logged.

**Backup:** nightly `mysqldump --single-transaction`, binary logs for point-in-time recovery, and a copy of the media
volume, all encrypted and stored off-host. Chroma is not critical to back up: chunk text lives in MySQL, so a
`rebuild_index` command restores it. A restore rehearsal is a release requirement.
