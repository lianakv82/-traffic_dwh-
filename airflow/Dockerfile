# Airflow 2.10.5 + зависимости ETL и модели МО проекта:
#   xlrd          — чтение .xls Росстата (справочник регионов);
#   scikit-learn, lightgbm, scipy, statsmodels, matplotlib — модель риска гибели в ДТП (ml/risk_model.py).
# pandas и psycopg2 уже есть в официальном образе; libgomp1 — системная библиотека OpenMP, нужна LightGBM.
FROM apache/airflow:2.10.5-python3.12
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && apt-get clean && rm -rf /var/lib/apt/lists/*
USER airflow
RUN pip install --no-cache-dir \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt" \
    xlrd==2.0.1 scikit-learn lightgbm statsmodels matplotlib pyarrow
