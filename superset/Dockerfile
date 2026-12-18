# Superset 6.1.0 + драйвер PostgreSQL: официальный образ «облегчён» и не содержит драйверов БД.
FROM apache/superset:6.1.0
USER root
RUN uv pip install --python /app/.venv/bin/python --no-cache psycopg2-binary==2.9.10
USER superset
