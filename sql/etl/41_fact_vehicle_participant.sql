-- Шаг fact_vehicle_participant: факты «ТС в ДТП» и «Участник ДТП» для пакета.
-- Дата, время, регион и вид ДТП берутся из записи ДТП того же пакета (файлы субъекта поступают вместе);
-- участники и ТС без записи ДТП в пакете не загружаются и учитываются проверкой качества.

CREATE TEMP TABLE tmp_acc ON COMMIT DROP AS
SELECT a.accident_id, f.date_key, f.time_key, f.region_key, f.accident_type_key,
       extract(year FROM a.accident_ts)::int AS accident_year
FROM stg.v_accident a
JOIN dwh.fact_accident f ON f.accident_id = a.accident_id;
CREATE INDEX ON tmp_acc (accident_id);

-- Исходы участников по ТС: число участников, погибших и раненых в каждом ТС.
CREATE TEMP TABLE tmp_persons ON COMMIT DROP AS
SELECT p.vehicle_id, count(*)::smallint AS persons_count,
       count(*) FILTER (WHERE h.is_dead)::smallint AS dead_count,
       count(*) FILTER (WHERE h.is_injured)::smallint AS injured_count
FROM stg.v_participant p
LEFT JOIN dwh.dim_health_status h ON h.health_status = p.health_status
WHERE p.vehicle_id IS NOT NULL
GROUP BY p.vehicle_id;
CREATE INDEX ON tmp_persons (vehicle_id);

DELETE FROM dwh.fact_vehicle f USING tmp_acc a WHERE f.accident_id = a.accident_id;
DELETE FROM dwh.fact_participant f USING tmp_acc a WHERE f.accident_id = a.accident_id;

INSERT INTO dwh.fact_vehicle (vehicle_id, accident_id, date_key, region_key, vehicle_model_key, color_key,
                              accident_type_key, vehicle_year, vehicle_age, persons_count, dead_count,
                              injured_count, batch_id)
SELECT v.vehicle_id, v.accident_id, a.date_key, a.region_key,
       coalesce(m.vehicle_model_key, -1), coalesce(c.color_key, -1), a.accident_type_key,
       v.vehicle_year,
       CASE WHEN a.accident_year - v.vehicle_year BETWEEN 0 AND 80 THEN a.accident_year - v.vehicle_year END,
       coalesce(p.persons_count, 0), coalesce(p.dead_count, 0), coalesce(p.injured_count, 0),
       v.batch_id
FROM stg.v_vehicle v
JOIN tmp_acc a ON a.accident_id = v.accident_id
LEFT JOIN dwh.dim_vehicle_model m ON m.vehicle_category = coalesce(v.category, 'Не указано')
                                  AND m.brand = coalesce(v.brand, 'Не указано')
                                  AND m.model = coalesce(v.model, 'Не указано')
LEFT JOIN dwh.dim_color c ON c.color = v.color
LEFT JOIN tmp_persons p ON p.vehicle_id = v.vehicle_id;

INSERT INTO dwh.fact_participant (participant_id, accident_id, vehicle_id, date_key, time_key, region_key,
                                  accident_type_key, role_key, gender_key, health_key, violation_group_key,
                                  driving_experience, is_dead, is_injured, batch_id)
SELECT p.participant_id, p.accident_id, p.vehicle_id, a.date_key, a.time_key, a.region_key, a.accident_type_key,
       coalesce(r.role_key, -1), coalesce(g.gender_key, -1), coalesce(h.health_key, -1),
       coalesce(vg.violation_group_key, -1),
       p.driving_experience,
       coalesce(h.is_dead, false)::int, coalesce(h.is_injured, false)::int,
       p.batch_id
FROM stg.v_participant p
JOIN tmp_acc a ON a.accident_id = p.accident_id
LEFT JOIN dwh.dim_participant_role r ON r.role = p.role
LEFT JOIN dwh.dim_gender g ON g.gender = p.gender
LEFT JOIN dwh.dim_health_status h ON h.health_status = p.health_status
LEFT JOIN dwh.dim_violation_group vg ON vg.violations = p.violations;
