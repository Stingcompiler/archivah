#!/bin/sh
# Once, on an empty database. The app is never a superuser: a superuser passes over the rules inside the database.
set -eu
psql -v ON_ERROR_STOP=1 -U postgres -d postgres \
  -v name="$ARCHIVAH_DB_NAME" -v role="$ARCHIVAH_DB_USER" -v password="$ARCHIVAH_DB_PASSWORD" <<'SQL'
create role :"role" login createdb nosuperuser password :'password';
create database :"name" owner :"role";
SQL
