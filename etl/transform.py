"""Преобразование: SQL-шаги построения измерений и фактов (sql/etl) и обновление витрин."""
import logging

from etl.db import cursor, logged_step, run_sql_file
from etl.settings import SQL_DIR

log = logging.getLogger("etl")

STEPS = {
    "dim_calendar_region": "10_dim_calendar_region.sql",
    "dim_accident": "20_dim_accident.sql",
    "dim_participant_vehicle": "30_dim_participant_vehicle.sql",
    "fact_accident": "40_fact_accident.sql",
    "fact_vehicle_participant": "41_fact_vehicle_participant.sql",
}


def run_step(step: str, **_) -> None:
    with logged_step(f"transform:{step}", "stg") as counters:
        counters["rows_out"] = run_sql_file(SQL_DIR / STEPS[step])


def refresh_marts(**_) -> None:
    """Обновить материализованные представления витрин; с уникальным индексом — без блокировки чтения."""
    with logged_step("mart:refresh", "dwh") as counters, cursor() as cur:
        cur.execute("""
            SELECT m.matviewname,
                   EXISTS (SELECT 1 FROM pg_indexes i WHERE i.schemaname = 'mart'
                           AND i.tablename = m.matviewname AND i.indexdef LIKE 'CREATE UNIQUE%')
            FROM pg_matviews m WHERE m.schemaname = 'mart' ORDER BY 1""")
        views = cur.fetchall()
        for name, has_unique in views:
            cur.execute(f"REFRESH MATERIALIZED VIEW {'CONCURRENTLY ' if has_unique else ''}mart.{name}")
            log.info("Витрина mart.%s обновлена", name)
        counters["rows_out"] = len(views)


def finish_batch(**_) -> None:
    with cursor() as cur:
        cur.execute("UPDATE meta.batch SET status = 'success', finished_at = now() WHERE status = 'running'")
        cur.execute("TRUNCATE stg.accident, stg.participant, stg.vehicle")   # stg хранит только текущий пакет
