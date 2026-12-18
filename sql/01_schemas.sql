-- Слои хранилища данных о ДТП (выполняется при первом создании БД).
--   stg  — промежуточный слой: данные пакета «как в источнике» (текст), очищаются перед каждым пакетом;
--   dwh  — чистый слой: модель Кимбалла («созвездие фактов»: ДТП, участники, ТС + общие измерения);
--   mart — слой витрин: агрегаты для BI и результаты модели МО (только чтение для пользователей);
--   meta — служебный слой: журнал загрузок, реестр пакетов и файлов, журнал миграций.
CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS dwh;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS meta;

CREATE TABLE IF NOT EXISTS meta.batch (
    batch_id      serial PRIMARY KEY,
    package_date  date        NOT NULL,          -- дата поступления пакета из источника
    package_dir   text        NOT NULL,
    files         int,
    bytes         bigint,
    status        text        NOT NULL DEFAULT 'running',   -- running / success / failed
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz
);

CREATE TABLE IF NOT EXISTS meta.source_file (
    file_id     serial PRIMARY KEY,
    batch_id    int    NOT NULL REFERENCES meta.batch,
    file_name   text   NOT NULL,
    entity      text   NOT NULL,                -- accidents / participants / vehicles
    oktmo       text,
    bytes       bigint NOT NULL,
    md5         text   NOT NULL,
    rows_loaded int,
    loaded_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS source_file_md5_idx ON meta.source_file (file_name, md5);

CREATE TABLE IF NOT EXISTS meta.load_log (
    load_id     bigserial PRIMARY KEY,
    dag_run_id  text,
    batch_id    int,
    step        text        NOT NULL,
    source      text,
    status      text        NOT NULL,
    rows_in     bigint,
    rows_out    bigint,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    message     text
);

CREATE TABLE IF NOT EXISTS meta.schema_migrations (
    version    text PRIMARY KEY,
    checksum   text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);
