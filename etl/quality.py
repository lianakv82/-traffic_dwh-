"""Проверки качества загрузки пакета: сверка фактов dwh с промежуточным слоем stg.

Критичные проверки останавливают конвейер (исключение → задача DAG падает, шаг failed в meta.load_log,
пакет не помечается успешным, витрины не обновляются). Информационные показатели пишутся в лог.
"""
import logging

from etl.db import cursor, logged_step

log = logging.getLogger("etl")

# (название, SQL → одно число, ожидаемое значение)
CHECKS = [
    ("ДТП пакета загружены в факт полностью",
     "SELECT (SELECT count(*) FROM stg.v_accident) - (SELECT count(*) FROM dwh.fact_accident f "
     "JOIN stg.v_accident a USING (accident_id))", 0),
    ("Число погибших в факте = в источнике",
     "SELECT (SELECT coalesce(sum(dead_count), 0) FROM stg.v_accident) - (SELECT coalesce(sum(f.dead_count), 0) "
     "FROM dwh.fact_accident f JOIN stg.v_accident a USING (accident_id))", 0),
    ("Число раненых в факте = в источнике",
     "SELECT (SELECT coalesce(sum(injured_count), 0) FROM stg.v_accident) - (SELECT coalesce(sum(f.injured_count), 0) "
     "FROM dwh.fact_accident f JOIN stg.v_accident a USING (accident_id))", 0),
    ("ДТП без субъекта РФ",
     "SELECT count(*) FROM dwh.fact_accident f JOIN stg.v_accident a USING (accident_id) WHERE f.region_key = -1", 0),
    ("ДТП без даты",
     "SELECT count(*) FROM dwh.fact_accident f JOIN stg.v_accident a USING (accident_id) WHERE f.date_key = -1", 0),
    ("Участники пакета с ДТП в пакете загружены полностью",
     "SELECT (SELECT count(*) FROM stg.v_participant p JOIN stg.v_accident a USING (accident_id)) "
     "- (SELECT count(*) FROM dwh.fact_participant f JOIN stg.v_accident a USING (accident_id))", 0),
    ("ТС пакета с ДТП в пакете загружены полностью",
     "SELECT (SELECT count(*) FROM stg.v_vehicle v JOIN stg.v_accident a USING (accident_id)) "
     "- (SELECT count(*) FROM dwh.fact_vehicle f JOIN stg.v_accident a USING (accident_id))", 0),
    ("Сумма весов мостов = 1 для каждой группы (групп с отклонением)",
     "SELECT (SELECT count(*) FROM (SELECT nearby_group_key FROM dwh.bridge_nearby_group GROUP BY 1 "
     "HAVING abs(sum(weight) - 1) > 0.001) a) + (SELECT count(*) FROM (SELECT road_factor_group_key "
     "FROM dwh.bridge_road_factor_group GROUP BY 1 HAVING abs(sum(weight) - 1) > 0.001) b) "
     "+ (SELECT count(*) FROM (SELECT violation_group_key FROM dwh.bridge_violation_group GROUP BY 1 "
     "HAVING abs(sum(weight) - 1) > 0.001) c)", 0),
]

INFO = [
    ("Строк в stg: ДТП / участники / ТС",
     "SELECT (SELECT count(*) FROM stg.accident) || ' / ' || (SELECT count(*) FROM stg.participant) || ' / ' "
     "|| (SELECT count(*) FROM stg.vehicle)"),
    ("Участники без ДТП в пакете (не загружены)",
     "SELECT count(*) FROM stg.v_participant p WHERE NOT EXISTS (SELECT 1 FROM stg.v_accident a "
     "WHERE a.accident_id = p.accident_id)"),
    ("Доля ДТП без координат, %",
     "SELECT round(100.0 * count(*) FILTER (WHERE longitude IS NULL) / nullif(count(*), 0), 2) FROM stg.v_accident"),
    ("Доля ДТП без района, %",
     "SELECT round(100.0 * count(*) FILTER (WHERE f.district_key = -1) / nullif(count(*), 0), 2) "
     "FROM dwh.fact_accident f JOIN stg.v_accident a USING (accident_id)"),
    ("ДТП, где погибших участников ≠ числу погибших в карточке ДТП, %",
     "SELECT round(100.0 * count(*) FILTER (WHERE coalesce(p.dead, 0) <> f.dead_count) / nullif(count(*), 0), 2) "
     "FROM dwh.fact_accident f JOIN stg.v_accident a USING (accident_id) LEFT JOIN (SELECT accident_id, "
     "sum(is_dead) dead FROM dwh.fact_participant GROUP BY 1) p USING (accident_id)"),
    ("Удалено в источнике (мягкое удаление), ДТП",
     "SELECT count(*) FROM stg.v_accident WHERE removed_date IS NOT NULL"),
]


def run_checks(**_) -> None:
    with logged_step("quality:checks", "dwh") as counters, cursor() as cur:
        failed = []
        for name, sql, expected in CHECKS:
            cur.execute(sql)
            value = cur.fetchone()[0]
            ok = value == expected
            log.info("[%s] %s: %s", "OK" if ok else "FAIL", name, value)
            if not ok:
                failed.append(f"{name}: {value} (ожидалось {expected})")
        for name, sql in INFO:
            cur.execute(sql)
            log.info("[INFO] %s: %s", name, cur.fetchone()[0])
        counters["rows_in"] = len(CHECKS)
        counters["rows_out"] = len(CHECKS) - len(failed)
        if failed:
            raise ValueError("Проверки качества не пройдены: " + "; ".join(failed))
