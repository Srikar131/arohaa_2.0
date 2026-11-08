#!/bin/sh
# Runs once, when the PostgreSQL data directory is empty. Creates the database and the three
# roles from brief P0-B2. Passwords come from the environment, never from a tracked file.
# None of these roles can bypass row-level security (SC-014).
set -eu

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname postgres \
  -v owner_password="$AROHHA_OWNER_DB_PASSWORD" \
  -v app_password="$AROHHA_APP_DB_PASSWORD" \
  -v platform_password="$AROHHA_PLATFORM_DB_PASSWORD" <<'SQL'
CREATE ROLE arohha_owner LOGIN PASSWORD :'owner_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE arohha_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE arohha_platform LOGIN PASSWORD :'platform_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

CREATE DATABASE arohha_local OWNER arohha_owner;
REVOKE ALL ON DATABASE arohha_local FROM PUBLIC;
GRANT CONNECT ON DATABASE arohha_local TO arohha_owner, arohha_app, arohha_platform;
SQL
