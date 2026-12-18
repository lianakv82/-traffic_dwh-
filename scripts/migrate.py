"""Версионированные миграции схемы хранилища (sql/migrations/NNN_*.sql).

Базовая структура создаётся DDL sql/01–08 при первом запуске контейнера PostgreSQL; изменения после
выпуска — только миграциями. Применённые версии и контрольные суммы хранятся в meta.schema_migrations;
каждая миграция выполняется в отдельной транзакции, ошибка останавливает выкатку. После миграций
повторно применяется идемпотентный DDL (CREATE … IF NOT EXISTS, CREATE OR REPLACE VIEW, COMMENT, GRANT),
чтобы новые объекты появились и на существующей базе.

Запуск: python scripts/migrate.py [--dry-run]   (параметры подключения — .env / переменные DWH_*)
"""
import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from etl.db import cursor  # noqa: E402

BASE = Path(__file__).resolve().parent.parent
MIGRATIONS = BASE / "sql/migrations"
# Идемпотентные части базового DDL, повторяемые после миграций (02/04 — stg и начальное наполнение — тоже идемпотентны).
REAPPLY = ["01_schemas.sql", "02_stg.sql", "03_dwh.sql", "04_dwh_seed.sql", "05_mart.sql", "06_bi_reader.sql",
           "08_ml.sql"]


def main(dry_run: bool) -> None:
    with cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS meta")
        cur.execute("""CREATE TABLE IF NOT EXISTS meta.schema_migrations (
                           version     text PRIMARY KEY,
                           checksum    text NOT NULL,
                           applied_at  timestamptz NOT NULL DEFAULT now())""")
        cur.execute("SELECT version, checksum FROM meta.schema_migrations")
        applied = dict(cur.fetchall())

    for path in sorted(MIGRATIONS.glob("*.sql")):
        sql = path.read_text(encoding="utf-8")
        checksum = hashlib.sha256(sql.encode()).hexdigest()
        if path.stem in applied:
            if applied[path.stem] != checksum:
                raise SystemExit(f"Миграция {path.name} изменена после применения — создайте новую миграцию")
            continue
        print(f"{'[dry-run] ' if dry_run else ''}применяю {path.name}")
        if not dry_run:
            with cursor() as cur:                                  # одна транзакция на миграцию
                cur.execute(sql)
                cur.execute("INSERT INTO meta.schema_migrations (version, checksum) VALUES (%s, %s)",
                            (path.stem, checksum))
    if not dry_run:
        for name in REAPPLY:
            with cursor() as cur:
                cur.execute((BASE / "sql" / name).read_text(encoding="utf-8"))
        print("Базовый DDL повторно применён (идемпотентно)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="показать, какие миграции будут применены")
    main(parser.parse_args().dry_run)
