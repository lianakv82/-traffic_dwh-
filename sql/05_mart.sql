-- Слой витрин (mart): материализованные представления над «созвездием» dwh для аналитических досок.
-- Обновляются задачей refresh_marts после каждой загрузки (REFRESH MATERIALIZED VIEW CONCURRENTLY —
-- доски читают старую версию до окончания обновления). Удалённые в источнике ДТП (is_removed) исключаются.

-- Численность населения на год: 2022–2024 — по Росстату, до 2022 — 2022 г., после 2024 — 2024 г.
CREATE OR REPLACE FUNCTION mart.population(p2022 int, p2023 int, p2024 int, y int) RETURNS int
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE WHEN y <= 2022 THEN p2022 WHEN y = 2023 THEN p2023 ELSE p2024 END
$$;

-- 1. ДТП по месяцам, субъектам, видам и тяжести — доска «Обзор аварийности».
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_accident_month AS
SELECT d.year, d.month, d.year_month, to_date(d.year_month || '-01', 'YYYY-MM-DD') AS month_start,
       r.region_name, r.federal_district, t.accident_type, t.type_group, s.severity,
       count(*)                                  AS accidents,
       count(*) FILTER (WHERE f.is_fatal)        AS fatal_accidents,
       sum(f.dead_count)                         AS dead,
       sum(f.injured_count)                      AS injured,
       sum(f.participants_count)                 AS participants,
       sum(f.vehicles_count)                     AS vehicles
FROM dwh.fact_accident f
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.dim_accident_type t USING (accident_type_key)
JOIN dwh.dim_severity s USING (severity_key)
WHERE NOT f.is_removed
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9;
CREATE UNIQUE INDEX IF NOT EXISTS mv_accident_month_uk
    ON mart.mv_accident_month (year_month, region_name, accident_type, severity);

-- 2. Субъекты по годам: относительные показатели на 100 тыс. жителей и тяжесть последствий.
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_region_year AS
SELECT d.year, r.region_name, r.federal_district, mart.population(r.pop_2022, r.pop_2023, r.pop_2024, d.year) AS population,
       count(*) AS accidents, sum(f.dead_count) AS dead, sum(f.injured_count) AS injured,
       round(100000.0 * count(*) / nullif(mart.population(r.pop_2022, r.pop_2023, r.pop_2024, d.year), 0), 1)          AS accidents_per_100k,
       round(100000.0 * sum(f.dead_count) / nullif(mart.population(r.pop_2022, r.pop_2023, r.pop_2024, d.year), 0), 2)  AS dead_per_100k,
       -- тяжесть последствий: погибших на 100 пострадавших
       round(100.0 * sum(f.dead_count) / nullif(sum(f.dead_count) + sum(f.injured_count), 0), 2) AS severity_index
FROM dwh.fact_accident f
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
WHERE NOT f.is_removed AND f.region_key <> -1
GROUP BY d.year, r.region_key;
CREATE UNIQUE INDEX IF NOT EXISTS mv_region_year_uk ON mart.mv_region_year (year, region_name);

-- 3. Время: день недели × час, тип дня (рабочий / выходной / праздничный) — доска «Условия и время».
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_time_pattern AS
SELECT d.year, r.federal_district, d.weekday_num, d.weekday_name, d.day_type, d.season,
       tm.hour, tm.hour_label, tm.part_of_day,
       count(*) AS accidents, count(*) FILTER (WHERE f.is_fatal) AS fatal_accidents,
       sum(f.dead_count) AS dead, sum(f.injured_count) AS injured
FROM dwh.fact_accident f
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_time tm USING (time_key)
JOIN dwh.dim_region r USING (region_key)
WHERE NOT f.is_removed
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9;
CREATE UNIQUE INDEX IF NOT EXISTS mv_time_pattern_uk
    ON mart.mv_time_pattern (year, federal_district, weekday_num, day_type, season, hour);

-- 4. Условия: освещение, погода, недостатки дороги, место (трасса / населённый пункт).
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_conditions AS
SELECT d.year, r.federal_district, l.light, l.is_dark, w.weather_group, t.type_group,
       rg.has_road_defect, rg.has_surface_defect, rg.has_marking_defect, rg.has_lighting_defect,
       ng.near_crossing, ng.near_intersection, ng.near_school, ng.on_open_road, f.is_road_km,
       count(*) AS accidents, count(*) FILTER (WHERE f.is_fatal) AS fatal_accidents,
       sum(f.dead_count) AS dead, sum(f.injured_count) AS injured
FROM dwh.fact_accident f
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.dim_light l USING (light_key)
JOIN dwh.dim_weather w USING (weather_key)
JOIN dwh.dim_accident_type t USING (accident_type_key)
JOIN dwh.dim_road_factor_group rg USING (road_factor_group_key)
JOIN dwh.dim_nearby_group ng USING (nearby_group_key)
WHERE NOT f.is_removed
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15;

-- 5. Недостатки дороги и объекты рядом — через мосты: accidents — число ДТП с признаком,
--    accidents_weighted — распределённое по весу 1/n (сумма по признакам = числу ДТП).
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_road_factors AS
SELECT d.year, r.federal_district, rf.factor_class, rf.road_factor,
       count(*) AS accidents, round(sum(b.weight), 1) AS accidents_weighted,
       count(*) FILTER (WHERE f.is_fatal) AS fatal_accidents, sum(f.dead_count) AS dead
FROM dwh.fact_accident f
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.bridge_road_factor_group b USING (road_factor_group_key)
JOIN dwh.dim_road_factor rf USING (road_factor_key)
WHERE NOT f.is_removed
GROUP BY 1, 2, 3, 4;

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_nearby_objects AS
SELECT d.year, r.federal_district, o.object_class, o.nearby_object,
       count(*) AS accidents, round(sum(b.weight), 1) AS accidents_weighted,
       count(*) FILTER (WHERE f.is_fatal) AS fatal_accidents, sum(f.dead_count) AS dead
FROM dwh.fact_accident f
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.bridge_nearby_group b USING (nearby_group_key)
JOIN dwh.dim_nearby_object o USING (nearby_object_key)
WHERE NOT f.is_removed
GROUP BY 1, 2, 3, 4;

-- 6. Участники: роль, пол, исход, стаж водителя — доска «Участники и транспортные средства».
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_participants AS
SELECT d.year, r.federal_district, ro.role_group, g.gender, h.outcome,
       CASE WHEN p.driving_experience IS NULL THEN 'Не указан'
            WHEN p.driving_experience < 2 THEN '0–1 год'
            WHEN p.driving_experience < 5 THEN '2–4 года'
            WHEN p.driving_experience < 10 THEN '5–9 лет'
            WHEN p.driving_experience < 20 THEN '10–19 лет'
            ELSE '20 лет и более' END AS experience_band,
       vg.has_violation, vg.has_speeding,
       count(*) AS persons, sum(p.is_dead) AS dead, sum(p.is_injured) AS injured
FROM dwh.fact_participant p
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.dim_participant_role ro USING (role_key)
JOIN dwh.dim_gender g USING (gender_key)
JOIN dwh.dim_health_status h USING (health_key)
JOIN dwh.dim_violation_group vg USING (violation_group_key)
WHERE ro.role_group <> 'ТС без участника'
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8;

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_violations AS
SELECT d.year, r.federal_district, ro.role_group, v.violation_class, v.violation,
       count(*) AS persons, round(sum(b.weight), 1) AS persons_weighted,
       count(DISTINCT p.accident_id) AS accidents
FROM dwh.fact_participant p
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.dim_participant_role ro USING (role_key)
JOIN dwh.bridge_violation_group b USING (violation_group_key)
JOIN dwh.dim_violation v USING (violation_key)
WHERE v.violation_class <> 'Нет нарушений'
GROUP BY 1, 2, 3, 4, 5;

-- 7. Транспортные средства: тип, марка, возраст.
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_vehicles AS
SELECT d.year, r.federal_district, m.category_group, m.brand, m.is_foreign_brand,
       CASE WHEN v.vehicle_age IS NULL THEN 'Не указан' WHEN v.vehicle_age < 3 THEN '0–2 года'
            WHEN v.vehicle_age < 6 THEN '3–5 лет' WHEN v.vehicle_age < 11 THEN '6–10 лет'
            WHEN v.vehicle_age < 16 THEN '11–15 лет' ELSE '16 лет и старше' END AS age_band,
       count(*) AS vehicles, sum(v.dead_count) AS dead, sum(v.injured_count) AS injured,
       round(avg(v.vehicle_age), 1) AS avg_age
FROM dwh.fact_vehicle v
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.dim_vehicle_model m USING (vehicle_model_key)
GROUP BY 1, 2, 3, 4, 5, 6;

-- 8. Очаги аварийности: ячейки сетки ≈ 500 × 500 м (0,005°) за последние 3 полных года и текущий год.
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_hotspots AS
SELECT r.region_name, r.federal_district,
       round(f.latitude / 0.005) * 0.005  AS lat,
       round(f.longitude / 0.005) * 0.005 AS lon,
       count(*) AS accidents, sum(f.dead_count) AS dead, sum(f.injured_count) AS injured,
       count(*) FILTER (WHERE t.type_group = 'Наезд на человека') AS pedestrian_hits,
       mode() WITHIN GROUP (ORDER BY f.address) AS typical_address
FROM dwh.fact_accident f
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.dim_accident_type t USING (accident_type_key)
WHERE NOT f.is_removed AND f.latitude IS NOT NULL
  AND d.year >= (SELECT max(year) - 3 FROM dwh.dim_date d2 JOIN dwh.fact_accident f2 USING (date_key))
GROUP BY 1, 2, 3, 4
HAVING count(*) >= 5;
