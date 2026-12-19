#!/bin/bash
# Development only: lets the test runner create its own separate database.
set -euo pipefail
MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot <<SQL
GRANT ALL PRIVILEGES ON \`test\_${MYSQL_DATABASE}%\`.* TO '${MYSQL_USER}'@'%';
SQL
