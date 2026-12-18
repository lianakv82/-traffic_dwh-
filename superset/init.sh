#!/bin/sh
# Разовая инициализация Superset: схема служебной БД, администратор, роли и права.
set -e
superset db upgrade
superset fab create-admin \
    --username "$SUPERSET_ADMIN_USER" --password "$SUPERSET_ADMIN_PASSWORD" \
    --firstname Admin --lastname VKR --email admin@localhost || true
superset init
