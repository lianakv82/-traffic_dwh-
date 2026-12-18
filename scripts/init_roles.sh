#!/usr/bin/env bash
# Первый запуск на новом компьютере: роли и служебные БД в PostgreSQL до старта Airflow и Superset.
#   bi_reader      — роль BI только для чтения витрин mart (права — sql/06_bi_reader.sql);
#   airflow_meta   — роль и БД метаданных Airflow;
#   superset_meta  — роль и БД метаданных Superset.
# Имена и пароли берутся из .env. Скрипт можно запускать повторно: существующее не пересоздаётся,
# пароли ролей приводятся к значениям из .env.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

docker compose up -d dwh-postgres
echo "Ожидание PostgreSQL…"
# Проверка по TCP: при первом запуске образ поднимает временный сервер только на сокете (DDL из sql/),
# затем перезапускает его; готов к работе только постоянный сервер.
until docker exec traffic_dwh_postgres pg_isready -h 127.0.0.1 -U "$DWH_USER" -d "$DWH_DB" >/dev/null 2>&1; do
    sleep 2
done

psql_dwh() {
    docker exec -i -e PGPASSWORD="$DWH_PASSWORD" traffic_dwh_postgres \
        psql -h 127.0.0.1 -U "$DWH_USER" -d "$DWH_DB" -v ON_ERROR_STOP=1 -q "$@"
}

role() {  # role <имя> <пароль>
    psql_dwh <<SQL
DO \$\$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$1') THEN
        CREATE ROLE "$1" LOGIN;
    END IF;
END \$\$;
ALTER ROLE "$1" PASSWORD '$2';
SQL
}

database() {  # database <имя> <владелец>
    if [ -z "$(psql_dwh -Atc "SELECT 1 FROM pg_database WHERE datname = '$1'")" ]; then
        psql_dwh -c "CREATE DATABASE \"$1\" OWNER \"$2\""
        echo "создана БД $1"
    fi
}

role "$BI_READER_USER" "$BI_READER_PASSWORD"
role "$AIRFLOW_DB_USER" "$AIRFLOW_DB_PASSWORD"
role "$SUPERSET_DB_USER" "$SUPERSET_DB_PASSWORD"
database "$AIRFLOW_DB" "$AIRFLOW_DB_USER"
database "$SUPERSET_DB" "$SUPERSET_DB_USER"

# Права bi_reader: при первом создании БД роли ещё не было, поэтому DDL прав выполняется повторно.
psql_dwh < sql/06_bi_reader.sql
echo "Роли и служебные БД готовы: $BI_READER_USER, $AIRFLOW_DB, $SUPERSET_DB"
