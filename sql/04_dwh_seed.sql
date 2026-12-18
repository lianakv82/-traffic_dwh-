-- Начальное наполнение: элементы «Не определено» (ключ -1), календарь и время суток.

INSERT INTO dwh.dim_date VALUES (-1, DATE '1900-01-01', 1900, 1, 1, 'Не определено', 'н/д', 1, 1, 'Не определено',
                                 'Не определено', false, false, false, 'Не определено')
ON CONFLICT DO NOTHING;

INSERT INTO dwh.dim_date (date_key, full_date, year, quarter, month, month_name, year_month, day_of_month,
                          weekday_num, weekday_name, season, is_weekend, is_day_off, day_type)
SELECT to_char(d, 'YYYYMMDD')::int, d, extract(year FROM d), extract(quarter FROM d), extract(month FROM d),
       (ARRAY['Январь','Февраль','Март','Апрель','Май','Июнь','Июль','Август','Сентябрь','Октябрь','Ноябрь','Декабрь'])
           [extract(month FROM d)::int],
       to_char(d, 'YYYY-MM'), extract(day FROM d), extract(isodow FROM d),
       (ARRAY['Понедельник','Вторник','Среда','Четверг','Пятница','Суббота','Воскресенье'])[extract(isodow FROM d)::int],
       CASE WHEN extract(month FROM d) IN (12, 1, 2) THEN 'Зима' WHEN extract(month FROM d) IN (3, 4, 5) THEN 'Весна'
            WHEN extract(month FROM d) IN (6, 7, 8) THEN 'Лето' ELSE 'Осень' END,
       extract(isodow FROM d) IN (6, 7), extract(isodow FROM d) IN (6, 7),
       CASE WHEN extract(isodow FROM d) IN (6, 7) THEN 'Выходной' ELSE 'Рабочий' END
FROM generate_series(DATE '2015-01-01', DATE '2027-12-31', interval '1 day') AS g(d)
ON CONFLICT DO NOTHING;

INSERT INTO dwh.dim_time VALUES (-1, NULL, NULL, 'Не определено', 'Не определено', false) ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_time
SELECT h * 100 + m, h, m, lpad(h::text, 2, '0') || ':00–' || lpad(h::text, 2, '0') || ':59',
       CASE WHEN h < 6 THEN 'Ночь' WHEN h < 12 THEN 'Утро' WHEN h < 18 THEN 'День' ELSE 'Вечер' END,
       h IN (7, 8, 17, 18)
FROM generate_series(0, 23) h, generate_series(0, 59) m
ON CONFLICT DO NOTHING;

INSERT INTO dwh.dim_region (region_key, oktmo_code, region_name) VALUES (-1, '-1', 'Не определено') ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_district (district_key, oktmo_code, region_name, district_name)
    VALUES (-1, '-1', 'Не определено', 'Не определено') ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_accident_type VALUES (-1, 'Не определено', 'Прочее') ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_severity VALUES (-1, 'Не определено', 0) ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_light VALUES (-1, 'Не определено', false, NULL) ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_weather VALUES (-1, 'Не определено', false, false, false, false, false, false, false, false, 'Не установлено')
    ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_participant_group VALUES (-1, 'Не определено', false, false, false, false, false)
    ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_nearby_group VALUES (-1, 'Не определено', 0, false, false, false, false, false) ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_road_factor_group VALUES (-1, 'Не определено', 0, false, false, false, false) ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_participant_role VALUES (-1, 'Не определено', 'Прочее') ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_gender VALUES (-1, 'Не определено') ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_health_status VALUES (-1, 'Не определено', 'Не определено', false, false) ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_violation_group VALUES (-1, 'Не определено', 0, false, false, false) ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_vehicle_model VALUES (-1, 'Не определено', 'Не определено', 'Не определено', 'Прочее', NULL)
    ON CONFLICT DO NOTHING;
INSERT INTO dwh.dim_color VALUES (-1, 'Не определено') ON CONFLICT DO NOTHING;
