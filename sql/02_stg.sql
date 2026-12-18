-- Промежуточный слой (stg). Таблицы повторяют файлы источника: все поля — текст, чтобы загрузка COPY
-- не падала на «грязных» значениях; приведение типов и очистка — в представлениях stg.v_*.
-- batch_id и src_file заполняются из параметров сеанса, которые задаёт ETL перед COPY.
-- Таблицы UNLOGGED: данные пакета можно перезагрузить из слоя raw, журнал WAL для них не нужен.

CREATE UNLOGGED TABLE IF NOT EXISTS stg.accident (
    id                     text,
    tags                   text,
    category               text,
    region                 text,
    county                 text,
    address                text,
    longitude              text,
    latitude               text,
    nearby                 text,
    datetime               text,
    light                  text,
    weather                text,
    road_conditions        text,
    participants_count     text,
    participant_categories text,
    severity               text,
    dead_count             text,
    injured_count          text,
    oktmo                  text,
    level                  text,
    empt_number            text,
    removed_from_source    text,
    batch_id int  DEFAULT current_setting('etl.batch_id')::int,
    src_file text DEFAULT current_setting('etl.src_file')
);

CREATE UNLOGGED TABLE IF NOT EXISTS stg.participant (
    accident_id                 text,
    vehicle_id                  text,
    participant_id              text,
    role                        text,
    gender                      text,
    violations                  text,
    health_status               text,
    years_of_driving_experience text,
    batch_id int  DEFAULT current_setting('etl.batch_id')::int,
    src_file text DEFAULT current_setting('etl.src_file')
);

CREATE UNLOGGED TABLE IF NOT EXISTS stg.vehicle (
    accident_id text,
    vehicle_id  text,
    category    text,
    brand       text,
    model       text,
    color       text,
    year        text,
    batch_id int  DEFAULT current_setting('etl.batch_id')::int,
    src_file text DEFAULT current_setting('etl.src_file')
);

-- Внешние справочники: численность населения (Росстат, XLS) и производственный календарь (HTTP API).
CREATE TABLE IF NOT EXISTS stg.region_ref (
    oktmo_code       text PRIMARY KEY,
    region_name      text NOT NULL,
    federal_district text,
    pop_2022         int,
    pop_2023         int,
    pop_2024         int,
    pop_2024_urban   int,
    pop_2024_rural   int
);

CREATE TABLE IF NOT EXISTS stg.calendar_day (
    day_date     date PRIMARY KEY,
    day_type     text NOT NULL,     -- 'Нерабочий' / 'Предпраздничный' (сокращённый рабочий день)
    source       text NOT NULL DEFAULT 'xmlcalendar.ru'
);

-- ---------------------------------------------------------------------------------------------
-- Очищенные представления пакета: приведение типов, обрезка пробелов, пустые строки → NULL,
-- одна строка на ключ (при повторе записи в пакете берётся последняя загруженная).
-- ---------------------------------------------------------------------------------------------
CREATE OR REPLACE VIEW stg.v_accident AS
SELECT DISTINCT ON (a.id::bigint)
    a.id::bigint                                                  AS accident_id,
    nullif(btrim(a.category), '')                                 AS category,
    nullif(btrim(a.region), '')                                   AS region_name,
    nullif(btrim(a.county), '')                                   AS district_name,
    nullif(btrim(a.address), '')                                  AS address,
    -- координаты вне территории России и «заглушки» 37.000 / 55.000 (центр по умолчанию) — пропуск
    CASE WHEN a.longitude ~ '^-?[0-9.]+$' AND a.longitude::numeric BETWEEN 19 AND 191
              AND a.longitude::numeric <> trunc(a.longitude::numeric)
         THEN a.longitude::numeric(9, 6) END                      AS longitude,
    CASE WHEN a.latitude ~ '^-?[0-9.]+$' AND a.latitude::numeric BETWEEN 41 AND 82
              AND a.latitude::numeric <> trunc(a.latitude::numeric)
         THEN a.latitude::numeric(9, 6) END                       AS latitude,
    nullif(btrim(a.nearby), '')                                   AS nearby,
    a.datetime::timestamp                                         AS accident_ts,
    nullif(btrim(a.light), '')                                    AS light,
    nullif(btrim(a.weather), '')                                  AS weather,
    nullif(btrim(a.road_conditions), '')                          AS road_conditions,
    coalesce(nullif(a.participants_count, '')::int, 0)            AS participants_count,
    nullif(btrim(a.participant_categories), '')                   AS participant_categories,
    nullif(btrim(a.severity), '')                                 AS severity,
    coalesce(nullif(a.dead_count, '')::int, 0)                    AS dead_count,
    coalesce(nullif(a.injured_count, '')::int, 0)                 AS injured_count,
    -- у федеральной территории «Сириус» код ОКТМО в наборе не заполнен: условный код 00000001
    coalesce(lpad(nullif(btrim(a.oktmo), ''), 8, '0'),
             CASE WHEN btrim(a.region) = 'Сириус' THEN '00000001' END) AS oktmo_code,
    nullif(a.removed_from_source, '')::date                       AS removed_date,
    a.batch_id,
    a.src_file
FROM stg.accident a
WHERE a.id ~ '^[0-9]+$' AND a.datetime ~ '^\d{4}-\d{2}-\d{2}'
ORDER BY a.id::bigint, a.ctid DESC;

CREATE OR REPLACE VIEW stg.v_vehicle AS
SELECT DISTINCT ON (v.vehicle_id)
    v.accident_id::bigint                                         AS accident_id,
    btrim(v.vehicle_id)                                           AS vehicle_id,
    nullif(btrim(v.category), '')                                 AS category,
    nullif(upper(btrim(v.brand)), '')                             AS brand,
    nullif(btrim(v.model), '')                                    AS model,
    nullif(btrim(v.color), '')                                    AS color,
    CASE WHEN v.year ~ '^[0-9]{4}(\.0)?$' AND split_part(v.year, '.', 1)::int BETWEEN 1900 AND 2027
         THEN split_part(v.year, '.', 1)::int END                 AS vehicle_year,
    v.batch_id
FROM stg.vehicle v
WHERE v.accident_id ~ '^[0-9]+$' AND nullif(btrim(v.vehicle_id), '') IS NOT NULL
ORDER BY v.vehicle_id, v.ctid DESC;

CREATE OR REPLACE VIEW stg.v_participant AS
SELECT DISTINCT ON (p.participant_id)
    p.accident_id::bigint                                         AS accident_id,
    nullif(btrim(p.vehicle_id), '')                               AS vehicle_id,
    btrim(p.participant_id)                                       AS participant_id,
    nullif(btrim(p.role), '')                                     AS role,
    nullif(btrim(p.gender), '')                                   AS gender,
    nullif(btrim(p.violations), '')                               AS violations,
    -- двойные пробелы внутри формулировок источника нормализуются, иначе одно состояние даёт два значения
    nullif(regexp_replace(btrim(p.health_status), '\s+', ' ', 'g'), '') AS health_status,
    CASE WHEN p.years_of_driving_experience ~ '^[0-9]+(\.0)?$'
              AND split_part(p.years_of_driving_experience, '.', 1)::int BETWEEN 0 AND 80
         THEN split_part(p.years_of_driving_experience, '.', 1)::int END AS driving_experience,
    p.batch_id
FROM stg.participant p
WHERE p.accident_id ~ '^[0-9]+$' AND nullif(btrim(p.participant_id), '') IS NOT NULL
ORDER BY p.participant_id, p.ctid DESC;
