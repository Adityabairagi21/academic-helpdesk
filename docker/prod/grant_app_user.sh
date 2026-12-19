#!/bin/bash
# Runs after every migration, because new tables need rights too.
set -euo pipefail
export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"
run() { mysql -hmysql -uroot --batch --skip-column-names "$@"; }

# Rows in these tables are history: they can be added and read, never changed.
# apps/core/tests/test_operations.py compares this list with the models.
HISTORY="ai_processing_logs audit_logs notification_delivery_logs query_assignment_history
query_attachments query_draft_sources query_messages query_status_history"

run <<SQL
CREATE USER IF NOT EXISTS '$MYSQL_APP_USER'@'%' IDENTIFIED BY '$MYSQL_APP_PASSWORD';
ALTER USER '$MYSQL_APP_USER'@'%' IDENTIFIED BY '$MYSQL_APP_PASSWORD';
SQL

tables=$(run -e "SELECT table_name FROM information_schema.tables WHERE table_schema = '$MYSQL_DATABASE'")
for table in $tables; do
  rights="SELECT, INSERT, UPDATE, DELETE"
  for item in $HISTORY; do
    if [ "$table" = "$item" ]; then rights="SELECT, INSERT"; fi
  done
  echo "GRANT $rights ON \`$MYSQL_DATABASE\`.\`$table\` TO '$MYSQL_APP_USER'@'%';"
done | run
echo "Rights are set for $(echo "$tables" | wc -w) tables."
