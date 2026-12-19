# 8. Operations guide

For the person who installs and runs the portal on a server.

## 8.1 What the server needs

| Part | Minimum | Notes |
|---|---|---|
| Portal, MySQL, Redis, Chroma | 4 CPU cores, 8 GB RAM, 100 GB SSD | Linux with Docker Engine and Compose |
| AI workers | 8 more cores and 12 GB RAM | `chat` and `documents` each load their own models |
| Language model | NVIDIA GPU, 8 GB for the 4B model, 24 GB for an 8B to 14B model | Can be a separate server: set `OLLAMA_URL` |
| Other | A domain name, a TLS certificate and an SMTP account | The portal will not start without email settings |

These are starting points, not measured limits. `docs/07` section 7.2 explains why the GPU decides how many questions can be answered.

## 8.2 Install

1. Put the code on the server and copy `.env.prod.example` to `.env.prod`. Replace every `change-me`. Make secrets with `openssl rand -hex 32`, then run `chmod 600 .env.prod`.
2. Put `fullchain.pem` and `privkey.pem` in the folder named by `TLS_DIR`.
3. Shorten the commands below:
   `alias dc='docker compose --env-file .env.prod -f compose.prod.yaml'`
4. Build the images: `dc build web chat`
5. Download the embedding model and the reranker (4.6 GB): `dc run --rm models`
6. With the GPU in this server:
   `dc --profile gpu up -d --wait ollama`, then
   `dc exec ollama ollama pull qwen3:4b-instruct-2507-q4_K_M`
7. Start everything: `dc --profile gpu up -d --wait` (leave out `--profile gpu` if Ollama runs elsewhere).
8. Make the first Admin: `dc exec web python manage.py createsuperuser`
9. Wait about two minutes while the `chat` worker loads the models. Sign in and open Manage, System status. Every part must say Working.
10. Open ports 80 and 443 only. MySQL, Redis, Chroma and Ollama publish no port, and must stay that way: they have no sign-in of their own.

Renew the certificate by replacing the two files, then run `dc exec nginx nginx -s reload`.

## 8.3 Database accounts

Migrations and backups use the owner account. The portal uses a second account that can add and read history (audit log, messages, status changes) but cannot change or delete it. `db-grants` sets these rights after every migration.

## 8.4 Update

1. Make a backup (8.5).
2. Get the new code and raise `VERSION` in `.env.prod`.
3. `dc build web chat && dc --profile gpu up -d --wait`

Migrations run by themselves. To go back, restore the backup with the old code. Do not only start the old version: the database may already have changed.

## 8.5 Backup and restore

Every night, for example from cron:

```
0 2 * * * /srv/helpdesk/scripts/backup.sh /srv/backups
```

A backup holds the database and the uploaded files, with checksums. It contains students' personal data in readable form, so keep it encrypted, copy it to another place, and decide with the college how long to keep it. The script does not delete old backups. Keep `.env.prod` safe separately: a backup does not contain it.

To restore on a new or empty installation:

1. Do steps 1 to 5 of 8.2.
2. `scripts/restore.sh /srv/backups/2026-12-19_020000`
3. Do steps 6 and 7 of 8.2.
4. `dc exec documents python manage.py rebuild_index` makes the document vectors again. Until it finishes, the assistant finds nothing. Similar queries are only found among queries analysed after the restore.

The script refuses a database that is not empty. Practise a restore twice a year.

## 8.6 When something stops

The portal keeps working without Redis, Chroma, Ollama and the workers. Only MySQL is essential.

| What stopped | What people notice | What happens afterwards |
|---|---|---|
| Ollama | The assistant says it is not available. Suggested replies fail | New queries are analysed when it returns, up to 5 attempts over about an hour. After that, an Admin can choose Analyse again |
| Chroma | The same, and new documents wait | Documents continue by themselves |
| Redis | The assistant says it is not available. Emails wait | Waiting emails go out within about a minute |
| `worker` or `beat` | Emails wait, resolved queries do not close by themselves | Continues by itself |
| `chat` | Questions close as failed after 4 minutes | Continues by itself |
| MySQL | Nothing works, `/health/ready` returns 503 | Continues by itself |

- `/health/live` and `/health/ready` are for monitoring. Manage, System status shows the rest, and how long the oldest work has waited.
- Logs: `dc logs --since 1h web`. Each line is JSON with a `request_id`, which is also shown in API errors. Logs never contain questions, queries or messages.

## 8.7 Changing the language model

Pull the new model in Ollama, then change it with `PATCH /api/v1/llm-configurations` as an Admin (`{"model_name": "..."}`). The change is checked and written to the audit log. Run the evaluation in `evaluation/README.md` before and after.
