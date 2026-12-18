-- Шаг dim_participant_vehicle: измерения участников и транспортных средств из пакета stg.

INSERT INTO dwh.dim_participant_role (role, role_group)
SELECT DISTINCT role,
       CASE WHEN role = 'Водитель' THEN 'Водитель'
            WHEN role = 'Пассажир' THEN 'Пассажир'
            WHEN role ~ '^Пешеход' THEN 'Пешеход'
            WHEN role ~ '^Велосипедист' THEN 'Велосипедист'
            WHEN role = 'без участника' THEN 'ТС без участника'
            ELSE 'Прочие участники' END
FROM stg.v_participant WHERE role IS NOT NULL
ON CONFLICT (role) DO NOTHING;

INSERT INTO dwh.dim_gender (gender)
SELECT DISTINCT gender FROM stg.v_participant WHERE gender IS NOT NULL
ON CONFLICT (gender) DO NOTHING;

-- Исход для здоровья: «Скончался …» (в течение 30 суток) — погиб; «Раненый …» и лечение в медорганизации — ранен.
INSERT INTO dwh.dim_health_status (health_status, outcome, is_dead, is_injured)
SELECT h,
       CASE WHEN h ~ '^Скончался' THEN 'Погиб'
            WHEN h ~ '^Раненый' OR h ~ '^Получил телесные повреждения с показанием к лечению в медицинских организациях \(кроме'
                THEN 'Ранен'
            WHEN h ~ 'к категории раненый не относится' THEN 'Травма без ранения'
            WHEN h = 'Не пострадал' THEN 'Не пострадал'
            ELSE 'Не определено' END,
       h ~ '^Скончался',
       h ~ '^Раненый' OR h ~ '^Получил телесные повреждения с показанием к лечению в медицинских организациях \(кроме'
FROM (SELECT DISTINCT health_status AS h FROM stg.v_participant WHERE health_status IS NOT NULL) s
ON CONFLICT (health_status) DO NOTHING;

-- ---------------- Нарушения ПДД: элементы, группы, мост ----------------
-- «Управление велосипедом, СИМ или мопедом …» — единое значение: перед «СИМ» не разделяем.
CREATE TEMP TABLE tmp_viol ON COMMIT DROP AS
SELECT g.violations, btrim(v) AS violation
FROM (SELECT DISTINCT violations FROM stg.v_participant WHERE violations IS NOT NULL) g,
     regexp_split_to_table(g.violations, ', (?=[А-ЯЁA-Z])(?!СИМ )') v;

INSERT INTO dwh.dim_violation (violation, violation_class)
SELECT DISTINCT violation,
       CASE WHEN violation = 'Нет нарушений' THEN 'Нет нарушений'
            WHEN violation ~* 'скорост' THEN 'Скорость'
            WHEN violation ~* 'встречн|обгон' THEN 'Выезд на встречную полосу, обгон'
            WHEN violation ~* 'очередност|преимуществ' THEN 'Очерёдность проезда'
            WHEN violation ~* 'дистанци|бокового интервала' THEN 'Дистанция и интервал'
            WHEN violation ~* '^нарушение правил проезда пешеходного перехода' THEN 'Проезд пешеходного перехода'
            WHEN violation ~* '^(переход|ходьба|неожиданный выход|нахождение на проезжей|игра на проезжей|движение вдоль проезжей|ожидание маршрутного|передвижение по проезжей)'
                THEN 'Нарушения пешеходов'
            WHEN violation ~* 'светофор|регулир|знаков|разметки' THEN 'Сигналы, знаки, разметка'
            WHEN violation ~* 'расположения ТС|перестроени|задним ходом|разворот|начале движения|поворота|кругов'
                THEN 'Маневрирование'
            WHEN violation ~* 'неисправн' THEN 'Техническая неисправность'
            ELSE 'Прочие нарушения' END
FROM tmp_viol
ON CONFLICT (violation) DO NOTHING;

INSERT INTO dwh.dim_violation_group (violations, violations_count, has_violation, has_speeding, has_oncoming)
SELECT t.violations, count(DISTINCT t.violation), bool_or(v.violation_class <> 'Нет нарушений'),
       bool_or(v.violation_class = 'Скорость'), bool_or(v.violation_class = 'Выезд на встречную полосу, обгон')
FROM tmp_viol t JOIN dwh.dim_violation v USING (violation)
GROUP BY t.violations
ON CONFLICT (violations) DO NOTHING;

INSERT INTO dwh.bridge_violation_group (violation_group_key, violation_key, weight)
SELECT g.violation_group_key, v.violation_key, round(1.0 / g.violations_count, 5)
FROM (SELECT DISTINCT violations, violation FROM tmp_viol) t
JOIN dwh.dim_violation_group g USING (violations)
JOIN dwh.dim_violation v USING (violation)
ON CONFLICT DO NOTHING;

-- ---------------- Модели ТС и цвета ----------------
INSERT INTO dwh.dim_vehicle_model (vehicle_category, brand, model, category_group, is_foreign_brand)
SELECT c, b, m,
       CASE WHEN c ~ 'класс|легков|Минивэны' THEN 'Легковой автомобиль'
            WHEN c ~* 'мотоцикл|мопед|мотороллер|квадр|мототранспорт|мототранспортные|трицикл|мотоколяск|мотовелосипед|снегоход|мотонарт'
                THEN 'Мототехника'
            WHEN c ~* 'велосипед|самокат|персональное электрическое|СИМ|моноколес|скейтборд|сигве' THEN 'Велосипед, СИМ'
            WHEN c ~* 'одноэтажн|одноярусн|двухэтажн|двухярусн|автобус|электробус|троллейбус|трамва' THEN 'Автобус, общественный транспорт'
            WHEN c ~* 'прицеп' THEN 'Прицеп, полуприцеп'
            WHEN c ~* 'тягач|фургон|бортов|самосвал|грузов|рефрижератор|цистерн|лесовоз|шасси|перевозки|цементовоз|бетоносмесител'
                THEN 'Грузовой автомобиль'
            WHEN c = 'Не указано' THEN 'Не указано'
            ELSE 'Спецтехника и прочие' END,
       CASE WHEN b ~ '^[A-Z]' THEN true WHEN b ~ '^ПРОЧИЕ' OR b = 'Не указано' THEN NULL ELSE false END
FROM (SELECT DISTINCT coalesce(category, 'Не указано') AS c, coalesce(brand, 'Не указано') AS b,
                      coalesce(model, 'Не указано') AS m
      FROM stg.v_vehicle) s
ON CONFLICT (vehicle_category, brand, model) DO NOTHING;

INSERT INTO dwh.dim_color (color)
SELECT DISTINCT color FROM stg.v_vehicle WHERE color IS NOT NULL AND color <> 'Не заполнено'
ON CONFLICT (color) DO NOTHING;
