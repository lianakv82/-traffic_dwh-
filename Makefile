# Хранилище данных о ДТП в России: команды развёртывания и эксплуатации.
# Нужны Docker с Docker Compose, make и Python 3 (только для make env). Порядок первого запуска:
#   make env  →  make init  →  make up  →  make load  →  (дождаться загрузки)  →  make dashboards
# Справка по командам: make help

COMPOSE   := docker compose
PG        := traffic_dwh_postgres
SCHEDULER := traffic_dwh_airflow_scheduler
SUPERSET  := traffic_dwh_superset
DAG       := traffic_dwh_etl
PY        := .venv/bin/python
# Порты из .env (для вывода адресов)
-include .env

.DEFAULT_GOAL := help
.PHONY: help env init up down restart status logs load etl dashboards migrate ml-report backup restore psql \
        destroy venv test test-integration lint diagrams docs

help:             ## список команд
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-17s %s\n", $$1, $$2}'

# ------------------------------------------------------------------ развёртывание
env:              ## создать .env из шаблона со случайными паролями и ключами
	python3 scripts/make_env.py

init:             ## первый запуск: сборка образов, роли и служебные БД Airflow и Superset
	@mkdir -p docs/ml
	$(COMPOSE) build
	bash scripts/init_roles.sh

up:               ## запустить PostgreSQL, Airflow и Superset
	@mkdir -p docs/ml
	$(COMPOSE) up -d
	@echo "Airflow:  http://127.0.0.1:$(AIRFLOW_PORT)   Superset: http://127.0.0.1:$(SUPERSET_PORT)"

down:             ## остановить сервисы (данные сохраняются)
	$(COMPOSE) stop

restart:          ## перезапустить сервисы
	$(COMPOSE) restart

status:           ## состояние сервисов, последние запуски DAG и пакеты
	$(COMPOSE) ps --format 'table {{.Name}}\t{{.Status}}'
	docker exec $(SCHEDULER) airflow dags list-runs -d $(DAG) -o table 2>/dev/null | head -12
	docker exec $(PG) sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c \
	  "SELECT batch_id, package_date, status, files, finished_at - started_at AS duration FROM meta.batch ORDER BY batch_id DESC LIMIT 8"'

logs:             ## журналы сервисов (Ctrl+C — выход)
	$(COMPOSE) logs -f --tail 50

# ------------------------------------------------------------------ данные
load:             ## первичная загрузка: 4 суточных пакета = весь набор (≈10 мин), DAG включается
	docker exec $(SCHEDULER) airflow dags unpause $(DAG)
	docker exec $(SCHEDULER) bash -c 'for i in 3 2 1 0; do \
	  airflow dags trigger $(DAG) -e "$$(date -u -d "-$$i day" +%F)T00:00:00+00:00" >/dev/null && \
	  echo "запущен пакет $$(date -u -d "-$$i day" +%F)"; done'
	@echo "Ход загрузки: make status или Airflow http://127.0.0.1:$(AIRFLOW_PORT)"

etl:              ## внеочередной запуск DAG за сегодня (обычно DAG запускается сам в 05:00 МСК)
	docker exec $(SCHEDULER) airflow dags trigger $(DAG)

dashboards:       ## создать или пересоздать 5 досок Superset
	docker exec $(SUPERSET) /app/.venv/bin/python /app/build_dashboards.py

migrate:          ## применить миграции схемы хранилища (sql/migrations)
	docker exec -w /opt/project $(SCHEDULER) python scripts/migrate.py

ml-report:        ## полный анализ МО: сравнение моделей, рисунки и метрики в docs/ml
	docker exec -w /opt/project $(SCHEDULER) python -m ml.risk_model

backup:           ## резервная копия хранилища и служебных БД в backups/
	bash scripts/backup.sh

restore:          ## восстановить хранилище из копии: make restore DIR=backups/<дата_время>
	@test -n "$(DIR)" || { echo "Укажите папку: make restore DIR=backups/<дата_время>"; ls backups 2>/dev/null; exit 1; }
	@read -p "Хранилище будет заменено данными из $(DIR). Введите yes: " a && [ "$$a" = yes ]
	docker stop $(SCHEDULER) traffic_dwh_airflow_webserver $(SUPERSET)
	docker cp $(DIR)/$(DWH_DB).dump $(PG):/tmp/restore.dump
	@# пустая база и восстановление без --clean: --clean не умеет удалять секционированные таблицы фактов
	docker exec $(PG) psql -U $(DWH_USER) -d postgres -v ON_ERROR_STOP=1 -q \
	  -c "DROP DATABASE IF EXISTS $(DWH_DB) WITH (FORCE)" -c "CREATE DATABASE $(DWH_DB)"
	docker exec $(PG) pg_restore -U $(DWH_USER) -d $(DWH_DB) --no-owner --exit-on-error /tmp/restore.dump
	docker exec $(PG) rm -f /tmp/restore.dump
	$(COMPOSE) up -d

psql:             ## консоль SQL хранилища
	docker exec -it $(PG) sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

destroy:          ## ВНИМАНИЕ: удалить контейнеры и ВСЕ данные хранилища (тома)
	@read -p "Удалить контейнеры и все данные хранилища? Введите yes: " a && [ "$$a" = yes ]
	$(COMPOSE) down -v

# ------------------------------------------------------------------ разработка и документация
venv:             ## окружение Python для тестов и сборки документов на хосте
	python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

test:             ## модульные тесты
	.venv/bin/pytest -q

test-integration: ## интеграционный тест ETL в отдельной БД (переменные DWH_* указывают на тестовую БД)
	ETL_TEST_DB=1 .venv/bin/pytest -q tests/test_pipeline.py

lint:             ## проверка стиля кода
	.venv/bin/ruff check etl dags ml scripts superset tests

diagrams:         ## схемы draw.io и PNG (нужен draw.io), общие файлы схем
	$(PY) scripts/gen_diagrams.py && $(PY) scripts/merge_drawio.py

docs: diagrams   ## схемы (PNG и draw.io)
