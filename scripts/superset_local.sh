#!/usr/bin/env bash
# Локальный Superset без Docker (стенд разработки): служебная БД и витрины — в локальном PostgreSQL (.env).
# Запуск: scripts/superset_local.sh init   — первичная настройка; scripts/superset_local.sh run — веб-сервер.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
export SUPERSET_CONFIG_PATH="$PWD/superset/superset_config.py" FLASK_APP=superset
SS="${SUPERSET_VENV:-../.superset-venv}/bin"
case "${1:-run}" in
  init)
    "$SS/superset" db upgrade
    "$SS/superset" fab create-admin --username "$SUPERSET_ADMIN_USER" --firstname Admin --lastname VKR \
      --email admin@example.local --password "$SUPERSET_ADMIN_PASSWORD"
    "$SS/superset" init ;;
  run)
    exec "$SS/gunicorn" -w 4 -k gthread --threads 8 --timeout 300 -b "127.0.0.1:${SUPERSET_PORT:-8089}" \
      "superset.app:create_app()" ;;
esac
