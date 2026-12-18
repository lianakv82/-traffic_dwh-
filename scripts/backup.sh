#!/usr/bin/env bash
# Резервное копирование: хранилище и служебные БД Airflow/Superset (pg_dump, сжатый формат).
#   backups/<дата_время>/<база>.dump — локальная копия, хранится BACKUP_KEEP_DAYS дней (по умолчанию 7);
#   при заданном BACKUP_S3_BUCKET копия выгружается в Object Storage (S3-совместимое, Yandex Cloud).
# Восстановление хранилища: make restore DIR=backups/<дата_время> (в Windows: traffic.cmd restore <папка>)
# Расписание (cron на сервере): 30 2 * * *  cd /opt/traffic-dwh && scripts/backup.sh >> backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

STAMP=$(date +%Y%m%d_%H%M)
DIR="backups/$STAMP"
mkdir -p "$DIR"
for DB in "$DWH_DB" "$AIRFLOW_DB" "$SUPERSET_DB"; do
    docker exec -e PGPASSWORD="$DWH_PASSWORD" traffic_dwh_postgres \
        pg_dump -U "$DWH_USER" -d "$DB" -Fc --no-owner > "$DIR/$DB.dump"
    echo "$(date '+%F %T') $DB: $(du -h "$DIR/$DB.dump" | cut -f1)"
done

if [ -n "${BACKUP_S3_BUCKET:-}" ]; then
    docker run --rm -v "$PWD/$DIR:/backup:ro" \
        -e AWS_ACCESS_KEY_ID="$BACKUP_S3_KEY_ID" -e AWS_SECRET_ACCESS_KEY="$BACKUP_S3_SECRET" \
        amazon/aws-cli --endpoint-url=https://storage.yandexcloud.net \
        s3 cp /backup "s3://$BACKUP_S3_BUCKET/traffic-dwh/$STAMP/" --recursive
fi

find backups -mindepth 1 -maxdepth 1 -type d -mtime +"${BACKUP_KEEP_DAYS:-7}" -exec rm -rf {} +
