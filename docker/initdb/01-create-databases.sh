#!/usr/bin/env bash
set -euo pipefail

create_database_and_user() {
  local database=$1
  local user=$2
  local password=$3

  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<-EOSQL
    DO
    \$do\$
    BEGIN
      IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = '${user}') THEN
        CREATE ROLE ${user} LOGIN PASSWORD '${password}';
      END IF;
    END
    \$do\$;

    SELECT 'CREATE DATABASE ${database} OWNER ${user}'
    WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${database}')\gexec

    GRANT ALL PRIVILEGES ON DATABASE ${database} TO ${user};
EOSQL
}

create_database_and_user "shorts" "shorts" "${POSTGRES_PASSWORD}"
create_database_and_user "n8n" "n8n" "${N8N_POSTGRES_PASSWORD}"
