#!/bin/bash
# Put a backup into an EMPTY installation:  scripts/restore.sh /path/to/backups/2026-12-19_140000
# See docs/08-operations.md.
set -euo pipefail
cd "$(dirname "$0")/.."
folder="$(cd "${1:?Give the folder of one backup}" && pwd)"
compose=(docker compose --env-file "${ENV_FILE:-.env.prod}" -f "${COMPOSE_FILE_NAME:-compose.prod.yaml}")
(cd "$folder" && sha256sum -c SHA256SUMS)

"${compose[@]}" up -d --wait mysql redis chroma
sql() { "${compose[@]}" exec -T mysql sh -c 'MYSQL_PWD=$MYSQL_ROOT_PASSWORD exec mysql -uroot --batch --skip-column-names "$MYSQL_DATABASE" '"$1"; }
if [ "$(sql '-e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()"')" != "0" ]; then
  echo "This database is not empty. Nothing was changed." >&2
  exit 1
fi
gzip -dc "$folder/database.sql.gz" | sql ""
# Migrates if the backup is from an older version, sets the rights and starts the portal.
"${compose[@]}" up -d --wait web
gzip -dc "$folder/media.tar.gz" | "${compose[@]}" exec -T web tar -C /data/media -xf -
echo "Restored. Start everything with 'up -d --wait', then run:"
echo "  ${compose[*]} exec documents python manage.py rebuild_index"
