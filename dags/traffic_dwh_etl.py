"""DAG ежесуточной загрузки хранилища данных о ДТП.

Конвейер (логика шагов — пакет etl, SQL — sql/etl):

    build_references → load_references ─┐
    receive_package → load_stg ──────────┴→ dim_calendar_region → dim_accident → dim_participant_vehicle
        → fact_accident → fact_vehicle_participant → quality_checks → refresh_marts → ml_risk_model → finish_batch

receive_package регистрирует суточный пакет источника (¼ набора, data/landing/<ds>/), load_stg загружает
изменившиеся файлы в stg командой COPY. Измерения пополняются (upsert), факты пакета перезаписываются
(удаление по accident_id + вставка), поэтому любую задачу можно перезапустить без дублей. Проверки качества
останавливают конвейер до обновления витрин. Каждый шаг пишет результат в meta.load_log.
"""
import pendulum
from airflow.decorators import dag
from airflow.operators.python import PythonOperator

from etl import extract, quality, references, transform
from ml import risk_model

DIM_STEPS = ["dim_calendar_region", "dim_accident", "dim_participant_vehicle"]
FACT_STEPS = ["fact_accident", "fact_vehicle_participant"]


@dag(
    dag_id="traffic_dwh_etl",
    description="ДТП (CSV по субъектам, ¼ набора в сутки) + Росстат + производственный календарь → stg → dwh → mart → МО",
    schedule="0 2 * * *",                     # ежедневно в 02:00 UTC (05:00 МСК), после выгрузки источника
    start_date=pendulum.datetime(2026, 12, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,                        # пакеты загружаются строго по очереди
    default_args={"retries": 2, "retry_delay": pendulum.duration(minutes=10),
                  "execution_timeout": pendulum.duration(hours=2)},
    tags=["vkr", "dwh", "traffic"],
)
def traffic_dwh_etl():
    build_refs = PythonOperator(task_id="build_references", python_callable=references.build_references)
    load_refs = PythonOperator(task_id="load_references", python_callable=references.load_references)
    receive = PythonOperator(task_id="receive_package", python_callable=extract.receive_package)
    load_stg = PythonOperator(task_id="load_stg", python_callable=extract.load_stg)

    def sql_task(step):
        return PythonOperator(task_id=step, python_callable=transform.run_step, op_kwargs={"step": step})

    dims = [sql_task(s) for s in DIM_STEPS]
    facts = [sql_task(s) for s in FACT_STEPS]
    checks = PythonOperator(task_id="quality_checks", python_callable=quality.run_checks)
    marts = PythonOperator(task_id="refresh_marts", python_callable=transform.refresh_marts)
    ml = PythonOperator(task_id="ml_risk_model", python_callable=risk_model.train_and_score)
    finish = PythonOperator(task_id="finish_batch", python_callable=transform.finish_batch)

    build_refs >> load_refs
    receive >> load_stg
    [load_refs, load_stg] >> dims[0]
    chain = dims + facts + [checks, marts, ml, finish]
    for upstream, downstream in zip(chain, chain[1:]):
        upstream >> downstream


traffic_dwh_etl()
