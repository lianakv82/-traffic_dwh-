"""Подключение к хранилищу, выполнение SQL-файлов и журнал загрузок meta.load_log."""
import logging
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg2

from etl.settings import dwh_dsn

log = logging.getLogger("etl")


def connect():
    return psycopg2.connect(**dwh_dsn(), application_name="traffic_dwh_etl")


@contextmanager
def cursor():
    """Курсор в отдельной транзакции: commit при успехе, rollback при ошибке."""
    conn = connect()
    try:
        with conn, conn.cursor() as cur:
            yield cur
    finally:
        conn.close()


def current_batch_id():
    """Последний незавершённый пакет (его создаёт задача receive_package)."""
    row = query_one("SELECT max(batch_id) FROM meta.batch WHERE status = 'running'")
    return row[0] if row else None


@contextmanager
def logged_step(step: str, source: str | None = None):
    """Шаг ETL с записью в meta.load_log: running → success / failed; counters — rows_in / rows_out."""
    run_id = os.environ.get("AIRFLOW_CTX_DAG_RUN_ID", "local")
    counters = {"rows_in": None, "rows_out": None}
    with cursor() as cur:
        cur.execute(
            "INSERT INTO meta.load_log (dag_run_id, batch_id, step, source, status) "
            "VALUES (%s, (SELECT max(batch_id) FROM meta.batch), %s, %s, 'running') RETURNING load_id",
            (run_id, step, source),
        )
        load_id = cur.fetchone()[0]
    log.info("Шаг %s начат (load_id=%s)", step, load_id)
    try:
        yield counters
    except Exception as exc:
        _finish(load_id, "failed", counters, str(exc)[:2000])
        log.exception("Шаг %s завершился ошибкой", step)
        raise
    _finish(load_id, "success", counters, None)
    log.info("Шаг %s выполнен: rows_in=%s rows_out=%s", step, counters["rows_in"], counters["rows_out"])


def _finish(load_id, status, counters, message):
    with cursor() as cur:
        cur.execute(
            "UPDATE meta.load_log SET status = %s, rows_in = %s, rows_out = %s, finished_at = now(), message = %s "
            "WHERE load_id = %s",
            (status, counters["rows_in"], counters["rows_out"], message, load_id),
        )


def run_sql_file(path: Path) -> int:
    """Выполнить SQL-скрипт в одной транзакции; вернуть число строк последней команды."""
    with cursor() as cur:
        cur.execute(path.read_text(encoding="utf-8"))
        return cur.rowcount


def query_one(sql: str, params=None):
    with cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()
