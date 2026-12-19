# Academic Helpdesk

A portal where students ask a college for help. An assistant answers questions from the college's own documents and shows its sources. Anything it cannot answer goes to staff as a query that is tracked until it is resolved.

- **Students** ask the assistant, send queries with attachments, follow progress and rate the help.
- **Staff** handle queries, with suggested replies, similar earlier queries and document search.
- **Admins** approve registrations, manage documents, staff and FAQs, and see reports.

All AI runs on the college's own computers. No question or document is sent to an outside AI service. The helpdesk keeps working when the AI is off.

## Try it on one computer

You need Docker Desktop, about 8 GB of memory for Docker, 25 GB of free disk and an NVIDIA GPU with 6 GB.

1. Copy `.env.example` to `.env` and replace each `change-me`.
2. `docker compose run --rm models` (4.6 GB, once)
3. `docker compose up -d --wait`
4. `docker compose exec ollama ollama pull qwen3:4b-instruct-2507-q4_K_M` (2.5 GB, once)
5. `docker compose exec web python manage.py seed_dev`, then open http://localhost:8080

## Read more

| For | File |
|---|---|
| Installing on a server, backups, problems | `docs/08-operations.md` |
| Students, staff and admins | `docs/09-user-guide.md` |
| Design | `docs/01` to `docs/07` |
| What was built, results and known limits | `DEVELOPMENT_PROGRESS.md` |
| Measuring the assistant | `evaluation/README.md` |

Built with Django, MySQL, Redis, Celery, Chroma, Ollama and Nginx.
