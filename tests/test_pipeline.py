"""Интеграционный тест: полный конвейер на выборке tests/data/source в чистой базе PostgreSQL 16.

Запуск только при ETL_TEST_DB=1 (в CI — сервис postgres; локально — отдельная пустая база):
    ETL_TEST_DB=1 DWH_HOST=127.0.0.1 DWH_PORT=5432 DWH_DB=traffic_test DWH_USER=... pytest tests/test_pipeline.py
Проверяется: DDL всех слоёв, загрузка справочников, приём пакета, stg → dwh, проверки качества, витрины,
повторный приём неизменённого пакета (пропуск по MD5) и идемпотентная перезагрузка (--force).
"""
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("ETL_TEST_DB") != "1", reason="нужна тестовая БД: ETL_TEST_DB=1")

ROOT = Path(__file__).resolve().parent.parent
DS = "2026-12-01"                  # день цикла, на который приходится группа с выборкой


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    from etl import db as etl_db
    from etl import references

    with etl_db.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS stg, dwh, mart, meta CASCADE")
    for f in sorted((ROOT / "sql").glob("0*.sql")):
        etl_db.run_sql_file(f)
    # справочник регионов собирается во временный каталог, чтобы не перезаписать data/reference
    ref = tmp_path_factory.mktemp("reference")
    references.REFERENCE_DIR, references.REGIONS_FILE = ref, ref / "regions.csv"
    return etl_db


def count(db, sql):
    return db.query_one(sql)[0]


def run_day(force=False):
    from etl import extract, quality, references, transform
    references.build_references()
    references.load_references()
    extract.receive_package(ds=DS)
    extract.load_stg(force=force)
    for step in transform.STEPS:
        transform.run_step(step)
    quality.run_checks()
    transform.refresh_marts()
    transform.finish_batch()


def test_full_load(db):
    run_day()
    assert count(db, "SELECT count(*) FROM dwh.fact_accident") == 300
    assert count(db, "SELECT count(*) FROM dwh.fact_participant") == 750
    assert count(db, "SELECT count(*) FROM dwh.fact_vehicle") == 440
    assert count(db, "SELECT count(*) FROM dwh.fact_accident WHERE region_key = -1 OR date_key = -1") == 0
    assert count(db, "SELECT count(DISTINCT federal_district) FROM dwh.dim_region WHERE region_key > 0") == 1
    assert count(db, "SELECT count(*) FROM meta.load_log WHERE status = 'failed'") == 0
    assert count(db, "SELECT sum(accidents) FROM mart.mv_accident_month") == \
        count(db, "SELECT count(*) FROM dwh.fact_accident WHERE NOT is_removed")


def test_calendar_marks_holidays(db):
    assert count(db, "SELECT day_type FROM dwh.dim_date WHERE full_date = '2025-01-01'") == "Праздничный"
    assert count(db, "SELECT day_type FROM dwh.dim_date WHERE full_date = '2025-11-01'") == "Предпраздничный"
    assert count(db, "SELECT day_type FROM dwh.dim_date WHERE full_date = '2025-11-03'") == "Праздничный"
    assert count(db, "SELECT day_type FROM dwh.dim_date WHERE full_date = '2025-11-08'") == "Выходной"


def test_unchanged_package_is_skipped(db):
    run_day()
    last = db.query_one("SELECT max(batch_id) FROM meta.batch")[0]
    assert count(db, f"SELECT count(*) FROM meta.source_file WHERE batch_id = {last}") == 0
    assert count(db, "SELECT count(*) FROM dwh.fact_accident") == 300


def test_forced_reload_is_idempotent(db):
    before = db.query_one("SELECT count(*), sum(dead_count), sum(injured_count) FROM dwh.fact_accident")
    run_day(force=True)
    after = db.query_one("SELECT count(*), sum(dead_count), sum(injured_count) FROM dwh.fact_accident")
    assert before == after
    assert count(db, "SELECT count(*) FROM dwh.fact_participant") == 750
