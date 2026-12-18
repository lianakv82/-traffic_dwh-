-- Чистый слой (dwh): многомерная модель по Р. Кимбаллу — «созвездие фактов».
--   Факты: fact_accident (строка = ДТП), fact_vehicle (строка = ТС в ДТП), fact_participant (строка = участник).
--   Общие (согласованные) измерения: dim_date, dim_time, dim_region, dim_district — связывают три факта.
--   Многозначные признаки ДТП (объекты рядом, недостатки дороги) и участника (нарушения ПДД) —
--   через группы и таблицы-мосты (group → bridge → член группы) с весом 1/n для распределения мер.
--   Комбинации погоды и категорий участников (до 25 значений) — измерения-комбинации с флагами.
-- Суррогатный ключ -1 во всех измерениях — элемент «Не определено» (факт не теряется при пропуске).
-- Факты секционированы по году (date_key), что ускоряет загрузку пакета и запросы за период.

-- ============================== Общие измерения ==============================
CREATE TABLE IF NOT EXISTS dwh.dim_date (
    date_key       int PRIMARY KEY,          -- ГГГГММДД
    full_date      date NOT NULL UNIQUE,
    year           smallint NOT NULL,
    quarter        smallint NOT NULL,
    month          smallint NOT NULL,
    month_name     text NOT NULL,
    year_month     text NOT NULL,            -- '2024-07'
    day_of_month   smallint NOT NULL,
    weekday_num    smallint NOT NULL,        -- 1 = понедельник … 7 = воскресенье
    weekday_name   text NOT NULL,
    season         text NOT NULL,
    is_weekend     boolean NOT NULL,         -- суббота / воскресенье
    is_day_off     boolean NOT NULL,         -- нерабочий день по производственному календарю
    is_preholiday  boolean NOT NULL DEFAULT false,
    day_type       text NOT NULL             -- Рабочий / Выходной / Праздничный / Предпраздничный
);

CREATE TABLE IF NOT EXISTS dwh.dim_time (
    time_key      smallint PRIMARY KEY,      -- ЧЧММ, -1 — не определено
    hour          smallint,
    minute        smallint,
    hour_label    text NOT NULL,             -- '07:00–07:59'
    part_of_day   text NOT NULL,             -- Ночь / Утро / День / Вечер
    is_rush_hour  boolean NOT NULL           -- 07–09 и 17–19 ч
);

CREATE TABLE IF NOT EXISTS dwh.dim_region (
    region_key       serial PRIMARY KEY,
    oktmo_code       text NOT NULL UNIQUE,   -- код ОКТМО субъекта (8 знаков)
    region_name      text NOT NULL,
    federal_district text NOT NULL DEFAULT 'Не определено',
    pop_2022         int,
    pop_2023         int,
    pop_2024         int,
    updated_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS dwh.dim_district (
    district_key  serial PRIMARY KEY,
    oktmo_code    text NOT NULL,             -- субъект
    region_name   text NOT NULL,
    district_name text NOT NULL,             -- муниципальное образование / район (поле county)
    UNIQUE (oktmo_code, district_name)
);

-- ============================== Измерения ДТП ==============================
CREATE TABLE IF NOT EXISTS dwh.dim_accident_type (
    accident_type_key  serial PRIMARY KEY,
    accident_type      text NOT NULL UNIQUE,  -- Столкновение, Наезд на пешехода …
    type_group         text NOT NULL          -- Столкновение / Наезд на человека / Наезд на объект / Опрокидывание / Прочее
);

CREATE TABLE IF NOT EXISTS dwh.dim_severity (
    severity_key  serial PRIMARY KEY,
    severity      text NOT NULL UNIQUE,       -- Легкий / Тяжёлый / С погибшими / Без пострадавших
    severity_rank smallint NOT NULL
);

CREATE TABLE IF NOT EXISTS dwh.dim_light (
    light_key    serial PRIMARY KEY,
    light        text NOT NULL UNIQUE,
    is_dark      boolean NOT NULL,
    is_lit       boolean                      -- освещение включено (для тёмного времени)
);

CREATE TABLE IF NOT EXISTS dwh.dim_weather (
    weather_key  serial PRIMARY KEY,
    weather      text NOT NULL UNIQUE,        -- комбинация: 'Дождь, Пасмурно'
    is_clear     boolean NOT NULL,
    is_cloudy    boolean NOT NULL,
    is_rain      boolean NOT NULL,
    is_snow      boolean NOT NULL,
    is_fog       boolean NOT NULL,
    is_blizzard  boolean NOT NULL,
    is_wind      boolean NOT NULL,
    is_extreme_temp boolean NOT NULL,
    weather_group text NOT NULL               -- Ясно / Пасмурно / Осадки / Туман / Метель и ветер / Не установлено
);

CREATE TABLE IF NOT EXISTS dwh.dim_participant_group (
    participant_group_key serial PRIMARY KEY,
    participant_categories text NOT NULL UNIQUE,
    has_pedestrians       boolean NOT NULL,
    has_children          boolean NOT NULL,
    has_cyclists          boolean NOT NULL,
    has_motorcyclists     boolean NOT NULL,
    has_public_transport  boolean NOT NULL
);

-- Группы многозначных признаков: group (уникальная комбинация) → bridge (вес 1/n) → элемент.
CREATE TABLE IF NOT EXISTS dwh.dim_nearby_object (
    nearby_object_key serial PRIMARY KEY,
    nearby_object     text NOT NULL UNIQUE,
    object_class      text NOT NULL            -- Перекрёсток / Пешеходный переход / Остановка / Застройка / Перегон / Прочее
);
CREATE TABLE IF NOT EXISTS dwh.dim_nearby_group (
    nearby_group_key serial PRIMARY KEY,
    nearby_text      text NOT NULL UNIQUE,
    objects_count    smallint NOT NULL,
    near_crossing    boolean NOT NULL,         -- пешеходный переход рядом
    near_intersection boolean NOT NULL,
    near_stop        boolean NOT NULL,         -- остановка общественного транспорта
    near_school      boolean NOT NULL,         -- образовательные / детские учреждения
    on_open_road     boolean NOT NULL          -- перегон без объектов притяжения
);
CREATE TABLE IF NOT EXISTS dwh.bridge_nearby_group (
    nearby_group_key  int NOT NULL REFERENCES dwh.dim_nearby_group,
    nearby_object_key int NOT NULL REFERENCES dwh.dim_nearby_object,
    weight            numeric(6, 5) NOT NULL,
    PRIMARY KEY (nearby_group_key, nearby_object_key)
);

CREATE TABLE IF NOT EXISTS dwh.dim_road_factor (
    road_factor_key serial PRIMARY KEY,
    road_factor     text NOT NULL UNIQUE,
    factor_class    text NOT NULL              -- Покрытие / Разметка и знаки / Освещение / Светофоры / Ограждения / Прочее / Не установлены
);
CREATE TABLE IF NOT EXISTS dwh.dim_road_factor_group (
    road_factor_group_key serial PRIMARY KEY,
    road_conditions       text NOT NULL UNIQUE,
    factors_count         smallint NOT NULL,
    has_road_defect       boolean NOT NULL,    -- есть хотя бы один недостаток (кроме «Не установлены»)
    has_surface_defect    boolean NOT NULL,
    has_marking_defect    boolean NOT NULL,
    has_lighting_defect   boolean NOT NULL
);
CREATE TABLE IF NOT EXISTS dwh.bridge_road_factor_group (
    road_factor_group_key int NOT NULL REFERENCES dwh.dim_road_factor_group,
    road_factor_key       int NOT NULL REFERENCES dwh.dim_road_factor,
    weight                numeric(6, 5) NOT NULL,
    PRIMARY KEY (road_factor_group_key, road_factor_key)
);

-- ============================== Измерения участников и ТС ==============================
CREATE TABLE IF NOT EXISTS dwh.dim_participant_role (
    role_key    serial PRIMARY KEY,
    role        text NOT NULL UNIQUE,
    role_group  text NOT NULL                  -- Водитель / Пассажир / Пешеход / Велосипедист / Прочее
);

CREATE TABLE IF NOT EXISTS dwh.dim_gender (
    gender_key serial PRIMARY KEY,
    gender     text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS dwh.dim_health_status (
    health_key     serial PRIMARY KEY,
    health_status  text NOT NULL UNIQUE,
    outcome        text NOT NULL,              -- Погиб / Ранен / Не пострадал / Не определено
    is_dead        boolean NOT NULL,
    is_injured     boolean NOT NULL
);

CREATE TABLE IF NOT EXISTS dwh.dim_violation (
    violation_key   serial PRIMARY KEY,
    violation       text NOT NULL UNIQUE,
    violation_class text NOT NULL              -- Скорость / Очерёдность / Пешеходы / Опьянение / Манёвр / Дистанция / Прочее / Нет нарушений
);
CREATE TABLE IF NOT EXISTS dwh.dim_violation_group (
    violation_group_key serial PRIMARY KEY,
    violations          text NOT NULL UNIQUE,
    violations_count    smallint NOT NULL,
    has_violation       boolean NOT NULL,
    has_speeding        boolean NOT NULL,
    has_oncoming        boolean NOT NULL      -- выезд на встречную полосу, обгон
);
CREATE TABLE IF NOT EXISTS dwh.bridge_violation_group (
    violation_group_key int NOT NULL REFERENCES dwh.dim_violation_group,
    violation_key       int NOT NULL REFERENCES dwh.dim_violation,
    weight              numeric(6, 5) NOT NULL,
    PRIMARY KEY (violation_group_key, violation_key)
);

CREATE TABLE IF NOT EXISTS dwh.dim_vehicle_model (
    vehicle_model_key serial PRIMARY KEY,
    vehicle_category  text NOT NULL,
    brand             text NOT NULL,
    model             text NOT NULL,
    category_group    text NOT NULL,           -- Легковой / Грузовой / Автобус / Мототехника / Прочее
    is_foreign_brand  boolean,
    UNIQUE (vehicle_category, brand, model)
);

CREATE TABLE IF NOT EXISTS dwh.dim_color (
    color_key serial PRIMARY KEY,
    color     text NOT NULL UNIQUE
);

-- ============================== Факты ==============================
-- ДТП: зерно — одно происшествие. accident_id — вырожденное измерение (идентификатор источника).
CREATE TABLE IF NOT EXISTS dwh.fact_accident (
    accident_id            bigint   NOT NULL,
    date_key               int      NOT NULL REFERENCES dwh.dim_date,
    time_key               smallint NOT NULL REFERENCES dwh.dim_time,
    region_key             int      NOT NULL REFERENCES dwh.dim_region,
    district_key           int      NOT NULL REFERENCES dwh.dim_district,
    accident_type_key      int      NOT NULL REFERENCES dwh.dim_accident_type,
    severity_key           int      NOT NULL REFERENCES dwh.dim_severity,
    light_key              int      NOT NULL REFERENCES dwh.dim_light,
    weather_key            int      NOT NULL REFERENCES dwh.dim_weather,
    participant_group_key  int      NOT NULL REFERENCES dwh.dim_participant_group,
    nearby_group_key       int      NOT NULL REFERENCES dwh.dim_nearby_group,
    road_factor_group_key  int      NOT NULL REFERENCES dwh.dim_road_factor_group,
    address                text,
    longitude              numeric(9, 6),
    latitude               numeric(9, 6),
    is_road_km             boolean  NOT NULL,  -- адрес на трассе (указан километр) — вне городской застройки
    participants_count     smallint NOT NULL,
    vehicles_count         smallint NOT NULL,
    dead_count             smallint NOT NULL,
    injured_count          smallint NOT NULL,
    is_fatal               boolean  NOT NULL,  -- есть погибшие (целевая переменная модели МО)
    is_removed             boolean  NOT NULL DEFAULT false,  -- удалено в источнике (мягкое удаление)
    removed_date           date,
    batch_id               int      NOT NULL,
    loaded_at              timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (accident_id, date_key)
) PARTITION BY RANGE (date_key);

-- ТС: зерно — транспортное средство в ДТП.
CREATE TABLE IF NOT EXISTS dwh.fact_vehicle (
    vehicle_id          text     NOT NULL,     -- '<accident_id>_<n>' — вырожденное измерение
    accident_id         bigint   NOT NULL,
    date_key            int      NOT NULL REFERENCES dwh.dim_date,
    region_key          int      NOT NULL REFERENCES dwh.dim_region,
    vehicle_model_key   int      NOT NULL REFERENCES dwh.dim_vehicle_model,
    color_key           int      NOT NULL REFERENCES dwh.dim_color,
    accident_type_key   int      NOT NULL REFERENCES dwh.dim_accident_type,
    vehicle_year        smallint,
    vehicle_age         smallint,              -- лет на дату ДТП
    persons_count       smallint NOT NULL,     -- участников в ТС
    dead_count          smallint NOT NULL,
    injured_count       smallint NOT NULL,
    batch_id            int      NOT NULL,
    PRIMARY KEY (vehicle_id, date_key)
) PARTITION BY RANGE (date_key);

-- Участники: зерно — участник ДТП (водитель, пассажир, пешеход …).
CREATE TABLE IF NOT EXISTS dwh.fact_participant (
    participant_id       text     NOT NULL,    -- '<accident_id>_<ТС>_<n>'
    accident_id          bigint   NOT NULL,
    vehicle_id           text,                 -- пусто — участник вне ТС (пешеход)
    date_key             int      NOT NULL REFERENCES dwh.dim_date,
    time_key             smallint NOT NULL REFERENCES dwh.dim_time,
    region_key           int      NOT NULL REFERENCES dwh.dim_region,
    accident_type_key    int      NOT NULL REFERENCES dwh.dim_accident_type,
    role_key             int      NOT NULL REFERENCES dwh.dim_participant_role,
    gender_key           int      NOT NULL REFERENCES dwh.dim_gender,
    health_key           int      NOT NULL REFERENCES dwh.dim_health_status,
    violation_group_key  int      NOT NULL REFERENCES dwh.dim_violation_group,
    driving_experience   smallint,
    is_dead              smallint NOT NULL,   -- 0/1 — аддитивные меры
    is_injured           smallint NOT NULL,
    batch_id             int      NOT NULL,
    PRIMARY KEY (participant_id, date_key)
) PARTITION BY RANGE (date_key);

-- Секции по годам 2015–2027 и секция по умолчанию для дат вне диапазона.
DO $$
DECLARE y int; t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['fact_accident', 'fact_vehicle', 'fact_participant'] LOOP
        FOR y IN 2015..2027 LOOP
            EXECUTE format('CREATE TABLE IF NOT EXISTS dwh.%I PARTITION OF dwh.%I FOR VALUES FROM (%s) TO (%s)',
                           t || '_' || y, t, y * 10000, (y + 1) * 10000);
        END LOOP;
        EXECUTE format('CREATE TABLE IF NOT EXISTS dwh.%I PARTITION OF dwh.%I DEFAULT', t || '_default', t);
    END LOOP;
END $$;

-- Индексы: повторная загрузка пакета (удаление по accident_id) и типовые фильтры витрин.
CREATE INDEX IF NOT EXISTS fact_accident_id_idx        ON dwh.fact_accident (accident_id);
CREATE INDEX IF NOT EXISTS fact_accident_region_idx    ON dwh.fact_accident (region_key, date_key);
CREATE INDEX IF NOT EXISTS fact_vehicle_accident_idx   ON dwh.fact_vehicle (accident_id);
CREATE INDEX IF NOT EXISTS fact_participant_accident_idx ON dwh.fact_participant (accident_id);
