-- Шаг dim_calendar_region: производственный календарь → dim_date; справочник Росстата → dim_region (SCD1).

-- 1. Календарь: для лет, присутствующих в stg.calendar_day, тип дня берётся из производственного календаря
--    (перенесённые рабочие субботы становятся рабочими, праздники в будни — нерабочими).
WITH years AS (SELECT DISTINCT extract(year FROM day_date)::int AS year FROM stg.calendar_day),
     d AS (
        SELECT dd.date_key, c.day_type, dd.weekday_num, dd.month, dd.day_of_month
        FROM dwh.dim_date dd
        JOIN years y ON y.year = dd.year
        LEFT JOIN stg.calendar_day c ON c.day_date = dd.full_date
     )
UPDATE dwh.dim_date t
SET is_day_off    = coalesce(d.day_type = 'Нерабочий', false),
    is_preholiday = coalesce(d.day_type = 'Предпраздничный', false),
    day_type = CASE
        WHEN d.day_type = 'Нерабочий' AND (d.weekday_num <= 5
              OR (d.month, d.day_of_month) IN ((1,1),(1,2),(1,3),(1,4),(1,5),(1,6),(1,7),(1,8),
                                               (2,23),(3,8),(5,1),(5,9),(6,12),(11,4)))
            THEN 'Праздничный'
        WHEN d.day_type = 'Нерабочий'       THEN 'Выходной'
        WHEN d.day_type = 'Предпраздничный' THEN 'Предпраздничный'
        ELSE 'Рабочий' END
FROM d
WHERE t.date_key = d.date_key;

-- 2. Регионы: вставка новых и обновление атрибутов существующих (SCD тип 1 — история численности
--    хранится в столбцах по годам, отдельные версии строк не нужны).
INSERT INTO dwh.dim_region (oktmo_code, region_name, federal_district, pop_2022, pop_2023, pop_2024)
SELECT oktmo_code, region_name, coalesce(federal_district, 'Не определено'), pop_2022, pop_2023, pop_2024
FROM stg.region_ref
ON CONFLICT (oktmo_code) DO UPDATE
SET region_name = EXCLUDED.region_name, federal_district = EXCLUDED.federal_district,
    pop_2022 = EXCLUDED.pop_2022, pop_2023 = EXCLUDED.pop_2023, pop_2024 = EXCLUDED.pop_2024, updated_at = now()
WHERE (dwh.dim_region.region_name, dwh.dim_region.federal_district, dwh.dim_region.pop_2022,
       dwh.dim_region.pop_2023, dwh.dim_region.pop_2024)
      IS DISTINCT FROM (EXCLUDED.region_name, EXCLUDED.federal_district, EXCLUDED.pop_2022,
                        EXCLUDED.pop_2023, EXCLUDED.pop_2024);

-- Субъекты, появившиеся в источнике раньше, чем в справочнике, добавляются с названием из набора.
INSERT INTO dwh.dim_region (oktmo_code, region_name)
SELECT DISTINCT a.oktmo_code, a.region_name
FROM stg.v_accident a
WHERE a.oktmo_code IS NOT NULL
ON CONFLICT (oktmo_code) DO NOTHING;
