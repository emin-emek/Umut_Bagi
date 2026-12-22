#!/bin/bash
# Veritabanı ilk kez oluşturulurken bir kez çalışır. Uygulama yönetici hesabıyla bağlanmaz.
set -euo pipefail

psql -v ON_ERROR_STOP=1 -v app_pw="$APP_DB_PASSWORD" -v backup_pw="$BACKUP_DB_PASSWORD" \
    --username "${POSTGRES_USER:-postgres}" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE umut_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE umut_backup LOGIN PASSWORD :'backup_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
SELECT current_database() AS db \gset
ALTER DATABASE :"db" OWNER TO umut_app;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO umut_backup;
-- Yedek hesabı her şeyi okur, hiçbir şeyi değiştiremez
GRANT pg_read_all_data TO umut_backup;
ALTER ROLE umut_backup SET default_transaction_read_only = on;
-- Takılı kalan işlem satırları kilitli tutamasın
ALTER ROLE umut_app SET idle_in_transaction_session_timeout = '60s';
ALTER ROLE umut_app SET lock_timeout = '15s';
SQL
