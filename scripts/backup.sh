#!/bin/bash
# Save the database and the uploaded files:  scripts/backup.sh /path/to/backups
# The vectors and models are not saved, because they can be made again.
set -euo pipefail
cd "$(dirname "$0")/.."
folder="${1:?Give the folder for backups}/$(date +%Y-%m-%d_%H%M%S)"
compose=(docker compose --env-file "${ENV_FILE:-.env.prod}" -f "${COMPOSE_FILE_NAME:-compose.prod.yaml}")
umask 077
mkdir -p "$folder"

# Files first: a file is never changed after it is saved, so a row in the later database copy can
# only lack its file if it arrived during the backup.
"${compose[@]}" exec -T mysql sh -c \
  'MYSQL_PWD=$MYSQL_ROOT_PASSWORD exec mysqldump -uroot --single-transaction --routines --no-tablespaces --set-gtid-purged=OFF "$MYSQL_DATABASE"' \
  | gzip > "$folder/database.sql.gz"
"${compose[@]}" exec -T web tar -C /data/media -cf - . | gzip > "$folder/media.tar.gz"

# mysqldump writes this line last, so its absence means the copy is incomplete.
gzip -dc "$folder/database.sql.gz" | tail -n 1 | grep -q "Dump completed"
gzip -t "$folder/media.tar.gz"
(cd "$folder" && sha256sum database.sql.gz media.tar.gz > SHA256SUMS)
echo "Saved to $folder"
