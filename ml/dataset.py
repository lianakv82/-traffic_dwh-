"""Набор данных для задачи МО «риск гибели в ДТП» из чистого слоя хранилища.

Строка — ДТП. Целевая переменная is_fatal — в ДТП есть погибшие (в течение 30 суток).
Признаки — только сведения, известные о ДТП без учёта его последствий: место, время, условия, вид ДТП,
состав участников и ТС, нарушения ПДД. Число погибших и раненых, тяжесть ДТП и состояние здоровья участников
в признаки не входят (утечка целевой переменной).
"""
import pandas as pd

from etl.db import connect

SQL = """
WITH p AS (
    SELECT p.accident_id,
           count(*) FILTER (WHERE ro.role_group = 'Водитель')                          AS drivers,
           count(*) FILTER (WHERE ro.role_group = 'Пешеход')                           AS pedestrians,
           count(*) FILTER (WHERE ro.role_group = 'Пассажир')                          AS passengers,
           bool_or(vg.has_speeding)                                                    AS any_speeding,
           bool_or(vg.has_oncoming)                                                    AS any_oncoming,
           bool_or(vg.has_violation AND ro.role_group = 'Пешеход')                     AS pedestrian_violation,
           min(p.driving_experience) FILTER (WHERE ro.role_group = 'Водитель')         AS min_experience,
           avg((g.gender = 'Мужской')::int) FILTER (WHERE ro.role_group = 'Водитель')  AS male_driver_share
    FROM dwh.fact_participant p
    JOIN dwh.dim_participant_role ro USING (role_key)
    JOIN dwh.dim_violation_group vg USING (violation_group_key)
    JOIN dwh.dim_gender g USING (gender_key)
    GROUP BY p.accident_id
), v AS (
    SELECT v.accident_id,
           avg(v.vehicle_age)                                                          AS avg_vehicle_age,
           bool_or(m.category_group = 'Грузовой автомобиль')                           AS has_truck,
           bool_or(m.category_group = 'Мототехника')                                   AS has_moto,
           bool_or(m.category_group = 'Автобус, общественный транспорт')               AS has_bus,
           bool_or(m.category_group = 'Велосипед, СИМ')                                AS has_bike_sim
    FROM dwh.fact_vehicle v
    JOIN dwh.dim_vehicle_model m USING (vehicle_model_key)
    GROUP BY v.accident_id
)
SELECT f.accident_id, d.year, d.month, d.weekday_num, d.day_type, d.season, tm.hour, tm.part_of_day,
       r.region_name, r.federal_district, t.accident_type, t.type_group,
       l.light, l.is_dark, coalesce(l.is_lit, true) AS is_lit, w.weather_group,
       ng.near_crossing, ng.near_intersection, ng.near_stop, ng.near_school, ng.on_open_road,
       rg.has_road_defect, rg.has_surface_defect, rg.has_marking_defect, rg.has_lighting_defect,
       pg.has_pedestrians, pg.has_children, pg.has_cyclists, pg.has_motorcyclists, pg.has_public_transport,
       f.is_road_km, f.participants_count, f.vehicles_count,
       coalesce(p.drivers, 0) AS drivers, coalesce(p.pedestrians, 0) AS pedestrians,
       coalesce(p.passengers, 0) AS passengers,
       coalesce(p.any_speeding, false) AS any_speeding, coalesce(p.any_oncoming, false) AS any_oncoming,
       coalesce(p.pedestrian_violation, false) AS pedestrian_violation,
       p.min_experience, p.male_driver_share,
       v.avg_vehicle_age, coalesce(v.has_truck, false) AS has_truck, coalesce(v.has_moto, false) AS has_moto,
       coalesce(v.has_bus, false) AS has_bus, coalesce(v.has_bike_sim, false) AS has_bike_sim,
       f.latitude, f.longitude,
       f.is_fatal
FROM dwh.fact_accident f
JOIN dwh.dim_date d USING (date_key)
JOIN dwh.dim_time tm USING (time_key)
JOIN dwh.dim_region r USING (region_key)
JOIN dwh.dim_accident_type t USING (accident_type_key)
JOIN dwh.dim_light l USING (light_key)
JOIN dwh.dim_weather w USING (weather_key)
JOIN dwh.dim_nearby_group ng USING (nearby_group_key)
JOIN dwh.dim_road_factor_group rg USING (road_factor_group_key)
JOIN dwh.dim_participant_group pg USING (participant_group_key)
LEFT JOIN p USING (accident_id)
LEFT JOIN v USING (accident_id)
WHERE NOT f.is_removed AND f.date_key <> -1 AND f.time_key <> -1
"""

CATEGORICAL = ["day_type", "season", "part_of_day", "region_name", "federal_district", "accident_type",
               "type_group", "light", "weather_group"]
BOOLEAN = ["is_dark", "is_lit", "near_crossing", "near_intersection", "near_stop", "near_school", "on_open_road",
           "has_road_defect", "has_surface_defect", "has_marking_defect", "has_lighting_defect", "has_pedestrians",
           "has_children", "has_cyclists", "has_motorcyclists", "has_public_transport", "is_road_km",
           "any_speeding", "any_oncoming", "pedestrian_violation", "has_truck", "has_moto", "has_bus",
           "has_bike_sim"]
NUMERIC = ["month", "weekday_num", "hour", "participants_count", "vehicles_count", "drivers", "pedestrians",
           "passengers", "min_experience", "male_driver_share", "avg_vehicle_age"]
FEATURES = CATEGORICAL + BOOLEAN + NUMERIC
TARGET = "is_fatal"


def load_dataset() -> pd.DataFrame:
    conn = connect()
    try:
        with conn.cursor(name="ml_dataset") as cur:     # серверный курсор — построчная выборка
            cur.itersize = 200_000
            cur.execute(SQL)
            cols = None
            chunks = []
            while True:
                rows = cur.fetchmany(200_000)
                if cols is None:
                    cols = [c.name for c in cur.description]
                if not rows:
                    break
                chunks.append(pd.DataFrame(rows, columns=cols))
    finally:
        conn.close()
    df = pd.concat(chunks, ignore_index=True)
    for c in BOOLEAN + [TARGET]:
        df[c] = df[c].astype(bool).astype("int8")
    for c in NUMERIC + ["latitude", "longitude"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("float32")
    for c in CATEGORICAL:
        df[c] = df[c].astype("category")
    return df
