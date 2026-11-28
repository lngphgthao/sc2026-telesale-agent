#!/bin/sh
# Áp supabase/migrations rồi seed.sql vào Postgres của Compose. File đã áp thì bỏ qua.
set -eu

sql() { psql -v ON_ERROR_STOP=1 -q "$@"; }

apply() {
  version="$1"
  file="$2"
  if [ "$(sql -tAc "SELECT 1 FROM supabase_migrations.schema_migrations WHERE version = '$version'")" = "1" ]; then
    return 0
  fi
  echo "[migrate] $(basename "$file")"
  sql -1 -f "$file" -c "INSERT INTO supabase_migrations.schema_migrations (version) VALUES ('$version')"
}

sql -f /docker/db-roles.sql
for file in /supabase/migrations/*.sql; do
  name="$(basename "$file")"
  apply "${name%%_*}" "$file"
done
apply seed /supabase/seed.sql
echo "[migrate] database is ready"
