-- Шаг fact_accident: факт «ДТП» для пакета. Идемпотентная перезагрузка: строки ДТП, присутствующих в пакете,
-- удаляются и вставляются заново (ДТП может быть уточнено в источнике, в том числе дата).
-- Ключи измерений ищутся по естественным ключам; не найденное значение → -1 («Не определено»).

CREATE TEMP TABLE tmp_vehicles ON COMMIT DROP AS
SELECT accident_id, count(*)::smallint AS vehicles_count FROM stg.v_vehicle GROUP BY accident_id;
CREATE INDEX ON tmp_vehicles (accident_id);

DELETE FROM dwh.fact_accident f USING stg.v_accident a WHERE f.accident_id = a.accident_id;

INSERT INTO dwh.fact_accident (
    accident_id, date_key, time_key, region_key, district_key, accident_type_key, severity_key, light_key,
    weather_key, participant_group_key, nearby_group_key, road_factor_group_key, address, longitude, latitude,
    is_road_km, participants_count, vehicles_count, dead_count, injured_count, is_fatal, is_removed, removed_date,
    batch_id)
SELECT a.accident_id,
       coalesce(d.date_key, -1),
       (extract(hour FROM a.accident_ts) * 100 + extract(minute FROM a.accident_ts))::smallint,
       coalesce(r.region_key, -1),
       coalesce(ds.district_key, -1),
       coalesce(t.accident_type_key, -1),
       coalesce(s.severity_key, -1),
       coalesce(l.light_key, -1),
       coalesce(w.weather_key, -1),
       coalesce(pg.participant_group_key, -1),
       coalesce(ng.nearby_group_key, -1),
       coalesce(rg.road_factor_group_key, -1),
       a.address, a.longitude, a.latitude,
       coalesce(a.address ~ '\d+\s*км', false),
       a.participants_count, coalesce(v.vehicles_count, 0), a.dead_count, a.injured_count,
       a.dead_count > 0,
       a.removed_date IS NOT NULL, a.removed_date,
       a.batch_id
FROM stg.v_accident a
LEFT JOIN dwh.dim_date d                 ON d.full_date = a.accident_ts::date
LEFT JOIN dwh.dim_region r               ON r.oktmo_code = a.oktmo_code
LEFT JOIN dwh.dim_district ds            ON ds.oktmo_code = a.oktmo_code AND ds.district_name = a.district_name
LEFT JOIN dwh.dim_accident_type t        ON t.accident_type = a.category
LEFT JOIN dwh.dim_severity s             ON s.severity = a.severity
LEFT JOIN dwh.dim_light l                ON l.light = a.light
LEFT JOIN dwh.dim_weather w              ON w.weather = a.weather
LEFT JOIN dwh.dim_participant_group pg   ON pg.participant_categories = a.participant_categories
LEFT JOIN dwh.dim_nearby_group ng        ON ng.nearby_text = a.nearby
LEFT JOIN dwh.dim_road_factor_group rg   ON rg.road_conditions = a.road_conditions
LEFT JOIN tmp_vehicles v                 ON v.accident_id = a.accident_id;
