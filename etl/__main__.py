"""Запуск конвейера без Airflow (отладка, первичная загрузка): python -m etl [--date ГГГГ-ММ-ДД] [--days N].

Выполняет те же функции и в том же порядке, что DAG traffic_dwh_etl.
"""
import argparse
import logging
from datetime import date, timedelta

from etl import extract, quality, references, transform

PIPELINE_STEPS = ["dim_calendar_region", "dim_accident", "dim_participant_vehicle", "fact_accident",
                  "fact_vehicle_participant"]


def run_day(ds: str, with_references: bool, with_ml: bool) -> None:
    if with_references:
        references.build_references()
        references.load_references()
    extract.receive_package(ds=ds)
    extract.load_stg()
    for step in PIPELINE_STEPS:
        transform.run_step(step)
    quality.run_checks()
    transform.refresh_marts()
    if with_ml:
        from ml import risk_model
        risk_model.train_and_score()
    transform.finish_batch()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=date.today().isoformat(), help="дата первого пакета")
    parser.add_argument("--days", type=int, default=1, help="число суточных пакетов подряд")
    parser.add_argument("--skip-references", action="store_true")
    parser.add_argument("--ml", action="store_true", help="переобучить модель МО после последнего пакета")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    start = date.fromisoformat(args.date)
    for i in range(args.days):
        ds = (start + timedelta(days=i)).isoformat()
        run_day(ds, with_references=(i == 0 and not args.skip_references), with_ml=(args.ml and i == args.days - 1))


if __name__ == "__main__":
    main()
