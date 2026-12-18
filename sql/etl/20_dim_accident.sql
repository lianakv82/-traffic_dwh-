-- Шаг dim_accident: измерения ДТП из пакета stg (новые значения добавляются, существующие не меняются).
-- Многозначные поля источника («Дождь, Пасмурно») разделяются по «, » перед заглавной буквой:
-- запятые внутри одного значения («Отсутствие, плохая различимость …») идут перед строчной буквой.

-- Районы (муниципальные образования) внутри субъекта.
INSERT INTO dwh.dim_district (oktmo_code, region_name, district_name)
SELECT DISTINCT a.oktmo_code, r.region_name, a.district_name
FROM stg.v_accident a
JOIN dwh.dim_region r ON r.oktmo_code = a.oktmo_code
WHERE a.district_name IS NOT NULL
ON CONFLICT (oktmo_code, district_name) DO NOTHING;

INSERT INTO dwh.dim_accident_type (accident_type, type_group)
SELECT DISTINCT category,
       CASE WHEN category = 'Столкновение' THEN 'Столкновение'
            WHEN category ~ '^Наезд на (пешехода|велосипедиста|лицо)' THEN 'Наезд на человека'
            WHEN category ~ '^Наезд на' THEN 'Наезд на препятствие, ТС, животное'
            WHEN category IN ('Съезд с дороги', 'Опрокидывание') THEN 'Съезд и опрокидывание'
            WHEN category = 'Падение пассажира' THEN 'Падение пассажира'
            ELSE 'Прочее' END
FROM stg.v_accident WHERE category IS NOT NULL
ON CONFLICT (accident_type) DO NOTHING;

INSERT INTO dwh.dim_severity (severity, severity_rank)
SELECT DISTINCT severity,
       CASE severity WHEN 'С погибшими' THEN 3 WHEN 'Тяжёлый' THEN 2 WHEN 'Легкий' THEN 1 ELSE 0 END
FROM stg.v_accident WHERE severity IS NOT NULL
ON CONFLICT (severity) DO NOTHING;

INSERT INTO dwh.dim_light (light, is_dark, is_lit)
SELECT DISTINCT light, light ~ '^В темное время', CASE WHEN light ~ '^В темное время' THEN light ~ 'включено$' END
FROM stg.v_accident WHERE light IS NOT NULL
ON CONFLICT (light) DO NOTHING;

INSERT INTO dwh.dim_weather (weather, is_clear, is_cloudy, is_rain, is_snow, is_fog, is_blizzard, is_wind,
                             is_extreme_temp, weather_group)
SELECT w, w ~ 'Ясно', w ~ 'Пасмурно', w ~ 'Дождь', w ~ 'Снегопад', w ~ 'Туман', w ~ 'Метель', w ~ 'ветер',
       w ~ 'Температура',
       CASE WHEN w ~ 'Метель|ветер' THEN 'Метель и ветер' WHEN w ~ 'Туман' THEN 'Туман'
            WHEN w ~ 'Дождь|Снегопад' THEN 'Осадки' WHEN w ~ 'Температура' THEN 'Экстремальная температура'
            WHEN w ~ 'Пасмурно' THEN 'Пасмурно' WHEN w ~ 'Ясно' THEN 'Ясно' ELSE 'Не установлено' END
FROM (SELECT DISTINCT weather AS w FROM stg.v_accident WHERE weather IS NOT NULL) s
ON CONFLICT (weather) DO NOTHING;

INSERT INTO dwh.dim_participant_group (participant_categories, has_pedestrians, has_children, has_cyclists,
                                       has_motorcyclists, has_public_transport)
SELECT c, c ~ 'Пешеходы', c ~ 'Дети', c ~ 'Велосипедисты', c ~ 'Мотоциклисты', c ~ 'Общ. транспорт'
FROM (SELECT DISTINCT participant_categories AS c FROM stg.v_accident WHERE participant_categories IS NOT NULL) s
ON CONFLICT (participant_categories) DO NOTHING;

-- ---------------- Объекты рядом с местом ДТП: элементы, группы, мост ----------------
CREATE TEMP TABLE tmp_nearby ON COMMIT DROP AS
SELECT g.nearby_text, btrim(rtrim(o, ';')) AS nearby_object
FROM (SELECT DISTINCT nearby AS nearby_text FROM stg.v_accident WHERE nearby IS NOT NULL) g,
     regexp_split_to_table(g.nearby_text, ', (?=[А-ЯЁA-Z])') o;

INSERT INTO dwh.dim_nearby_object (nearby_object, object_class)
SELECT DISTINCT nearby_object,
       CASE WHEN nearby_object ~* 'перекр[её]ст|пересечение с круговым' THEN 'Перекрёсток'
            WHEN nearby_object ~* 'пешеходный переход' THEN 'Пешеходный переход'
            WHEN nearby_object ~* '^остановка' THEN 'Остановка общественного транспорта'
            WHEN nearby_object ~* 'школа|детск|образовательн' THEN 'Образовательные и детские учреждения'
            WHEN nearby_object ~* '^перегон|^отсутствие в непосредственной' THEN 'Перегон'
            WHEN nearby_object ~* 'ж/д переезд' THEN 'Железнодорожный переезд'
            WHEN nearby_object ~* 'мост|эстакада|путепровод|тоннель' THEN 'Искусственные сооружения'
            WHEN nearby_object ~* 'жилые дома|внутридворовая|гараж' THEN 'Жилая застройка'
            WHEN nearby_object ~* 'торгов|азс|административ|спортивн|медицин|лечебн|религиозн|вокзал|аэропорт|автостоянк|предприятие|строительств|зоны отдыха'
                THEN 'Объекты притяжения'
            ELSE 'Прочее' END
FROM tmp_nearby
ON CONFLICT (nearby_object) DO NOTHING;

INSERT INTO dwh.dim_nearby_group (nearby_text, objects_count, near_crossing, near_intersection, near_stop,
                                  near_school, on_open_road)
SELECT t.nearby_text, count(DISTINCT t.nearby_object),
       bool_or(o.object_class = 'Пешеходный переход'), bool_or(o.object_class = 'Перекрёсток'),
       bool_or(o.object_class = 'Остановка общественного транспорта'),
       bool_or(o.object_class = 'Образовательные и детские учреждения'),
       bool_and(o.object_class = 'Перегон')
FROM tmp_nearby t JOIN dwh.dim_nearby_object o USING (nearby_object)
GROUP BY t.nearby_text
ON CONFLICT (nearby_text) DO NOTHING;

INSERT INTO dwh.bridge_nearby_group (nearby_group_key, nearby_object_key, weight)
SELECT g.nearby_group_key, o.nearby_object_key, round(1.0 / g.objects_count, 5)
FROM (SELECT DISTINCT nearby_text, nearby_object FROM tmp_nearby) t
JOIN dwh.dim_nearby_group g USING (nearby_text)
JOIN dwh.dim_nearby_object o USING (nearby_object)
ON CONFLICT DO NOTHING;

-- ---------------- Недостатки улично-дорожной сети: элементы, группы, мост ----------------
CREATE TEMP TABLE tmp_road ON COMMIT DROP AS
SELECT g.road_conditions, btrim(f) AS road_factor
FROM (SELECT DISTINCT road_conditions FROM stg.v_accident WHERE road_conditions IS NOT NULL) g,
     regexp_split_to_table(g.road_conditions, ', (?=[А-ЯЁA-Z])') f;

INSERT INTO dwh.dim_road_factor (road_factor, factor_class)
SELECT DISTINCT road_factor,
       CASE WHEN road_factor = 'Не установлены' THEN 'Не установлены'
            WHEN road_factor ~* 'освещени' THEN 'Освещение'
            WHEN road_factor ~* 'светофор' THEN 'Светофоры'
            WHEN road_factor ~* 'разметк|знак|ТСОД|направляющих|световозвращ' THEN 'Разметка и знаки'
            WHEN road_factor ~* 'покрыти|зимнего содержания|обочин|рельса|люков|разделительной' THEN 'Покрытие и содержание'
            WHEN road_factor ~* 'огражден' THEN 'Ограждения'
            WHEN road_factor ~* 'тротуар|остановочного' THEN 'Пешеходная инфраструктура'
            ELSE 'Прочее' END
FROM tmp_road
ON CONFLICT (road_factor) DO NOTHING;

INSERT INTO dwh.dim_road_factor_group (road_conditions, factors_count, has_road_defect, has_surface_defect,
                                       has_marking_defect, has_lighting_defect)
SELECT t.road_conditions, count(DISTINCT t.road_factor),
       bool_or(f.factor_class <> 'Не установлены'), bool_or(f.factor_class = 'Покрытие и содержание'),
       bool_or(f.factor_class = 'Разметка и знаки'), bool_or(f.factor_class = 'Освещение')
FROM tmp_road t JOIN dwh.dim_road_factor f USING (road_factor)
GROUP BY t.road_conditions
ON CONFLICT (road_conditions) DO NOTHING;

INSERT INTO dwh.bridge_road_factor_group (road_factor_group_key, road_factor_key, weight)
SELECT g.road_factor_group_key, f.road_factor_key, round(1.0 / g.factors_count, 5)
FROM (SELECT DISTINCT road_conditions, road_factor FROM tmp_road) t
JOIN dwh.dim_road_factor_group g USING (road_conditions)
JOIN dwh.dim_road_factor f USING (road_factor)
ON CONFLICT DO NOTHING;
