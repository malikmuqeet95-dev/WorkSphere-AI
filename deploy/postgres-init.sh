#!/bin/sh
# Evaluated by the official image only when initializing an empty volume.
# Unprivileged application role owns its own database but not the server.
psql --username "$POSTGRES_USER" --dbname postgres -v ON_ERROR_STOP=1 \
    -v app_password="$WORKSPHERE_DB_PASSWORD" <<'SQL'
CREATE ROLE worksphere LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'app_password';
CREATE DATABASE worksphere OWNER worksphere;
REVOKE CONNECT ON DATABASE worksphere FROM PUBLIC;
GRANT CONNECT ON DATABASE worksphere TO worksphere;
SQL
