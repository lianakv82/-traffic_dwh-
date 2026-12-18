"""Создание 5 аналитических досок (дашбордов) о ДТП в Apache Superset через REST API.

Доски строятся на витринах схемы mart (sql/05_mart.sql, sql/08_ml.sql):
  1. Обзор аварийности                 — mv_accident_month, mv_region_year
  2. Время и условия ДТП               — mv_time_pattern, mv_conditions, mv_road_factors, mv_nearby_objects
  3. Участники и транспортные средства — mv_participants, mv_violations, mv_vehicles
  4. Очаги аварийности                 — mv_hotspots (карта deck.gl и таблица мест концентрации ДТП)
  5. Риск гибели в ДТП (модель МО)     — ml_model_run, v_feature_importance, v_risk_region, ml_accident_risk

Подключение к хранилищу создаётся под ролью bi_reader (только чтение витрин). Скрипт идемпотентен: подключение
и наборы данных переиспользуются, доски с теми же slug и их графики пересоздаются.
Запуск: make dashboards (в контейнере Superset) или python superset/build_dashboards.py на хосте
(адрес Superset — SUPERSET_URL, учётные данные — переменные окружения или .env)
"""
import json
import os
import time
import uuid
from pathlib import Path

import requests

BASE = Path(__file__).resolve().parent.parent


def load_env():
    """Переменные из .env при запуске на хосте; в контейнере Superset их передаёт docker compose."""
    env = BASE / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


load_env()
URL = os.environ.get("SUPERSET_URL", f"http://127.0.0.1:{os.environ.get('SUPERSET_PORT', '8089')}")
PUBLIC_URL = os.environ.get("SUPERSET_PUBLIC_URL", URL)     # адрес для пользователя (в контейнере URL внутренний)
DATABASE_NAME = "DWH: ДТП в России"


# ---------------------------------------------------------------- API
class Superset:
    def __init__(self):
        self.s = requests.Session()
        token = self.s.post(f"{URL}/api/v1/security/login", json={
            "username": os.environ["SUPERSET_ADMIN_USER"], "password": os.environ["SUPERSET_ADMIN_PASSWORD"],
            "provider": "db", "refresh": False}).json()["access_token"]
        self.s.headers["Authorization"] = f"Bearer {token}"
        csrf = self.s.get(f"{URL}/api/v1/security/csrf_token/").json()["result"]
        self.s.headers.update({"X-CSRFToken": csrf, "Referer": URL})

    def call(self, method, path, **kwargs):
        for attempt in range(10):
            r = self.s.request(method, f"{URL}/api/v1/{path}", **kwargs)
            if r.status_code != 429:          # лимит Superset: 50 запросов в секунду — ждём и повторяем
                break
            time.sleep(1 + attempt)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:500]}")
        return r.json() if r.text else {}

    def find(self, resource, column, value):
        q = json.dumps({"filters": [{"col": column, "opr": "eq", "value": value}], "page_size": 100})
        return self.call("GET", f"{resource}/", params={"q": q})["result"]


# ---------------------------------------------------------------- подключение и наборы данных
DATASETS = ["mv_accident_month", "mv_region_year", "mv_time_pattern", "mv_conditions", "mv_road_factors",
            "mv_nearby_objects", "mv_participants", "mv_violations", "mv_vehicles", "mv_hotspots",
            "ml_model_run", "v_feature_importance", "v_risk_region", "ml_accident_risk"]

VERBOSE = {
    "year": "Год", "month": "Месяц", "year_month": "Год-месяц", "month_start": "Месяц",
    "region_name": "Субъект РФ", "federal_district": "Федеральный округ", "accident_type": "Вид ДТП",
    "type_group": "Группа вида ДТП", "severity": "Тяжесть", "accidents": "ДТП", "fatal_accidents": "ДТП с погибшими",
    "dead": "Погибло", "injured": "Ранено", "participants": "Участников", "vehicles": "ТС",
    "population": "Население", "accidents_per_100k": "ДТП на 100 тыс. жителей",
    "dead_per_100k": "Погибших на 100 тыс. жителей", "severity_index": "Тяжесть (погибших на 100 пострадавших)",
    "weekday_num": "№ дня недели", "weekday_name": "День недели", "day_type": "Тип дня", "season": "Сезон",
    "hour": "Час", "hour_label": "Час суток", "part_of_day": "Время суток", "light": "Освещённость",
    "is_dark": "Тёмное время", "weather_group": "Погода", "has_road_defect": "Недостатки дороги",
    "has_surface_defect": "Дефекты покрытия", "has_marking_defect": "Недостатки разметки и знаков",
    "has_lighting_defect": "Недостатки освещения", "near_crossing": "Пешеходный переход рядом",
    "near_intersection": "Перекрёсток рядом", "near_school": "Школа рядом", "on_open_road": "Перегон",
    "is_road_km": "Трасса", "factor_class": "Класс недостатка", "road_factor": "Недостаток дороги",
    "accidents_weighted": "ДТП (распределённо)", "object_class": "Класс объекта", "nearby_object": "Объект рядом",
    "role_group": "Участник", "gender": "Пол", "outcome": "Последствия", "experience_band": "Стаж водителя",
    "has_violation": "Есть нарушение", "has_speeding": "Нарушение скорости", "persons": "Человек",
    "violation_class": "Группа нарушений", "violation": "Нарушение ПДД", "persons_weighted": "Человек (распределённо)",
    "category_group": "Тип ТС", "brand": "Марка", "is_foreign_brand": "Иностранная марка", "age_band": "Возраст ТС",
    "avg_age": "Средний возраст ТС", "lat": "Широта", "lon": "Долгота", "pedestrian_hits": "Наездов на людей",
    "typical_address": "Адрес", "model_name": "Модель", "roc_auc": "ROC-AUC", "pr_auc": "PR-AUC",
    "feature": "Фактор", "importance": "Важность", "predicted_fatal_pct": "Прогноз доли ДТП с погибшими, %",
    "actual_fatal_pct": "Факт доли ДТП с погибшими, %", "high_risk_accidents": "ДТП высокого риска",
    "risk_band": "Уровень риска", "risk_score": "Прогноз вероятности гибели", "is_fatal": "Есть погибшие",
}


def ensure_database(api) -> int:
    """Подключение Superset к витринам под ролью только для чтения bi_reader."""
    found = api.find("database", "database_name", DATABASE_NAME)
    uri = (f"postgresql+psycopg2://{os.environ['BI_READER_USER']}:{os.environ['BI_READER_PASSWORD']}"
           f"@{os.environ.get('DWH_HOST', 'dwh-postgres')}:{os.environ.get('DWH_INTERNAL_PORT', '5432')}"
           f"/{os.environ['DWH_DB']}")
    body = {"database_name": DATABASE_NAME, "sqlalchemy_uri": uri, "expose_in_sqllab": True,
            "allow_dml": False, "allow_run_async": False}
    if found:
        api.call("PUT", f"database/{found[0]['id']}", json=body)
        return found[0]["id"]
    return api.call("POST", "database/", json=body)["id"]


def ensure_datasets(api) -> tuple[dict, dict]:
    """Наборы данных на витринах mart: {имя: id}, {имя: множество столбцов}."""
    db_id = ensure_database(api)
    ids, columns = {}, {}
    for name in DATASETS:
        found = [d for d in api.find("dataset", "table_name", name) if d["schema"] == "mart"]
        ds_id = found[0]["id"] if found else api.call(
            "POST", "dataset/", json={"database": db_id, "schema": "mart", "table_name": name})["id"]
        api.call("PUT", f"dataset/{ds_id}/refresh")
        ds = api.call("GET", f"dataset/{ds_id}")["result"]
        cols = [{"id": c["id"], "column_name": c["column_name"],
                 "verbose_name": VERBOSE.get(c["column_name"], c.get("verbose_name")),
                 "is_dttm": c["column_name"] == "month_start" or c["is_dttm"]}
                for c in ds["columns"]]
        api.call("PUT", f"dataset/{ds_id}", params={"override_columns": "false"}, json={"columns": cols})
        ids[name] = ds_id
        columns[name] = {c["column_name"] for c in ds["columns"]}
    return ids, columns


# ---------------------------------------------------------------- графики
def metric(sql, label):
    return {"expressionType": "SQL", "sqlExpression": sql, "label": label,
            "optionName": f"metric_{uuid.uuid4().hex[:8]}"}


def sql_filter(sql):
    return {"expressionType": "SQL", "sqlExpression": sql, "clause": "WHERE"}


def big_number(title, dataset, sql, label, fmt=",.1f", subtitle=""):
    return {"title": title, "dataset": dataset, "viz": "big_number_total", "params": {
        "metric": metric(sql, label), "subheader": subtitle, "y_axis_format": fmt,
        "header_font_size": 0.4, "subheader_font_size": 0.15}}


def order_case(column, values):
    """Ключ сортировки категорий в заданном (естественном) порядке."""
    whens = " ".join(f"WHEN '{v}' THEN {i}" for i, v in enumerate(values))
    return f"CASE {column} {whens} ELSE 99 END"


def order_num(column):
    """Ключ сортировки интервалов вида «2–4 года»: по первому числу, «Не указан» — в конце."""
    return f"COALESCE(substring({column} from '^[0-9]+')::int, 999)"


def x_expr(sql, label):
    return {"expressionType": "SQL", "label": label, "sqlExpression": sql}


def bar(title, dataset, x, sql, label, *, limit=None, horizontal=False, groupby=None, stack=False,
        percent=False, fmt=",.1f", filters=None, temporal=False, order=None):
    """Столбчатая диаграмма. order — SQL-ключ естественного порядка категорий (иначе — по убыванию меры)."""
    m = metric(sql, label)
    filters = list(filters or [])
    if limit:
        # Топ-N: строки с пустой мерой исключаются — в PostgreSQL NULL при сортировке DESC идут первыми.
        filters.append({"expressionType": "SQL", "sqlExpression": f"{sql} IS NOT NULL", "clause": "HAVING"})
    if horizontal and not temporal and isinstance(x, str):
        # Длинные подписи (МНН-комбинации, названия организаций) обрезаются, чтобы не ломать график.
        x = {"expressionType": "SQL", "label": VERBOSE.get(x, x),
             "sqlExpression": f"CASE WHEN length({x}) > 45 THEN left({x}, 43) || '…' ELSE {x} END"}
    params = {"x_axis": x, "metrics": [m], "groupby": groupby or [], "adhoc_filters": filters,
              "row_limit": limit or 10000, "orientation": "horizontal" if horizontal else "vertical",
              "show_legend": bool(groupby), "legendOrientation": "top", "legendType": "plain", "show_value": not stack,
              "y_axis_format": ".0%" if percent else fmt, "rich_tooltip": True, "truncateXAxis": True,
              "x_axis_title_margin": 15, "y_axis_title_margin": 15, "zoomable": False,
              "xAxisLabelInterval": 0}
    if temporal:
        params.update({"time_grain_sqla": "P1M", "x_axis_time_format": "%m.%Y"})
    elif order:
        # Скрытая мера-ключ: Superset сортирует по ней ось, но не рисует её.
        key = metric(f"MIN({order})", "Порядок")
        params.update({"timeseries_limit_metric": key, "order_desc": False,
                       "x_axis_sort": "Порядок", "x_axis_sort_asc": not horizontal})
    else:
        # Порядок и топ-N по мере: сортировка запроса + отображение по убыванию.
        params.update({"timeseries_limit_metric": m, "order_desc": True,
                       "x_axis_sort": label, "x_axis_sort_asc": horizontal})
    if stack:
        params["stack"] = "Stack"
    if percent:
        params["contributionMode"] = "row"
    return {"title": title, "dataset": dataset, "viz": "echarts_timeseries_bar", "params": params}


def pie(title, dataset, groupby, sql, label, limit=10, fmt=",.1f"):
    return {"title": title, "dataset": dataset, "viz": "pie", "params": {
        "metric": metric(sql, label), "groupby": [groupby], "row_limit": limit, "donut": True,
        "show_labels": True, "label_type": "percent", "labels_outside": True, "label_line": True,
        "show_legend": True, "legendOrientation": "bottom", "legendType": "plain", "number_format": fmt,
        "sort_by_metric": True, "outerRadius": 60, "innerRadius": 30, "adhoc_filters": []}}


def treemap(title, dataset, groupby, sql, label):
    return {"title": title, "dataset": dataset, "viz": "treemap_v2", "params": {
        "metric": metric(sql, label), "groupby": [groupby], "row_limit": 50, "number_format": ",.1f",
        "show_labels": True, "show_upper_labels": True, "label_type": "key_value", "adhoc_filters": []}}


def table(title, dataset, groupby, metrics, order_label, limit=50, filters=None):
    """Сводная таблица; metrics — (SQL, подпись[, формат]). Числа — полностью, с разделителем тысяч."""
    ms = [metric(sql, label) for sql, label, *_ in metrics]
    formats = {label: (rest[0] if rest else ",d") for _, label, *rest in metrics}
    order = next(m for m in ms if m["label"] == order_label)
    return {"title": title, "dataset": dataset, "viz": "table", "params": {
        "query_mode": "aggregate", "groupby": groupby, "metrics": ms, "timeseries_limit_metric": order,
        "order_desc": True, "row_limit": limit, "page_length": 15, "include_search": True,
        "show_cell_bars": True, "adhoc_filters": filters or [],
        "column_config": {label: {"d3NumberFormat": f} for label, f in formats.items()}}}


def raw_table(title, dataset, columns, order_col, limit=100, filters=None):
    return {"title": title, "dataset": dataset, "viz": "table", "params": {
        "query_mode": "raw", "all_columns": columns, "order_by_cols": [json.dumps([order_col, False])],
        "row_limit": limit, "page_length": 15, "include_search": True, "show_cell_bars": True,
        "adhoc_filters": filters or [],
        "column_config": {c: {"d3NumberFormat": ",d"} for c in columns}}}


def pivot(title, dataset, rows, cols, sql, label, filters):
    return {"title": title, "dataset": dataset, "viz": "pivot_table_v2", "params": {
        "groupbyRows": rows, "groupbyColumns": cols, "metrics": [metric(sql, label)],
        "aggregateFunction": "Sum", "valueFormat": ",.2f", "metricsLayout": "COLUMNS",
        "adhoc_filters": filters, "row_limit": 10000, "rowOrder": "key_a_to_z", "colOrder": "key_a_to_z"}}


def markdown(text):
    return {"markdown": text}


def line(title, dataset, x, sql, label, groupby=None, fmt=",.0f"):
    return {"title": title, "dataset": dataset, "viz": "echarts_timeseries_line", "params": {
        "x_axis": x, "time_grain_sqla": "P1M", "metrics": [metric(sql, label)], "groupby": groupby or [],
        "adhoc_filters": [], "row_limit": 10000, "show_legend": bool(groupby), "legendOrientation": "top",
        "rich_tooltip": True, "y_axis_format": fmt, "x_axis_time_format": "%m.%Y", "markerEnabled": False,
        "zoomable": True}}


def heatmap(title, dataset, x, y, sql, label, fmt=",.1f"):
    return {"title": title, "dataset": dataset, "viz": "heatmap_v2", "params": {
        "x_axis": x, "groupby": y, "metric": metric(sql, label), "adhoc_filters": [], "row_limit": 10000,
        "linear_color_scheme": "superset_seq_1", "normalize_across": "heatmap", "show_values": False,
        "show_legend": True, "value_bounds": [None, None], "y_axis_format": fmt, "sort_x_axis": "alpha_asc",
        "sort_y_axis": "alpha_desc", "left_margin": 60}}


def scatter_map(title, dataset):
    """Карта deck.gl с подложкой OpenStreetMap (ключ Mapbox не требуется)."""
    return {"title": title, "dataset": dataset, "viz": "deck_scatter", "params": {
        "spatial": {"type": "latlong", "latCol": "lat", "lonCol": "lon"}, "row_limit": 20000,
        "mapbox_style": "tile://https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "viewport": {"latitude": 56.5, "longitude": 60.0, "zoom": 2.6, "bearing": 0, "pitch": 0},
        "point_radius_fixed": {"type": "metric", "value": metric("SUM(accidents)", "ДТП")},
        "point_unit": "square_m", "min_radius": 2, "max_radius": 30, "multiplier": 10,
        "color_picker": {"r": 244, "g": 114, "b": 48, "a": 0.7}, "adhoc_filters": [],
        "autozoom": True, "js_columns": [], "dimension": None}}


# ---------------------------------------------------------------- доски
FATAL_PCT = "100.0 * SUM(fatal_accidents) / NULLIF(SUM(accidents), 0)"
SEVERITY = "100.0 * SUM(dead) / NULLIF(SUM(dead) + SUM(injured), 0)"
PER100K = "100000.0 * SUM({m}) / NULLIF(SUM(population), 0)"
WEEKDAY = ("weekday_num || ' ' || CASE weekday_num WHEN 1 THEN 'Пн' WHEN 2 THEN 'Вт' WHEN 3 THEN 'Ср' "
           "WHEN 4 THEN 'Чт' WHEN 5 THEN 'Пт' WHEN 6 THEN 'Сб' ELSE 'Вс' END")
ROAD_PLACE = "CASE WHEN is_road_km THEN 'Трасса (адрес с км)' ELSE 'Населённый пункт' END"

DASHBOARDS = [
    ("1. Обзор аварийности", "traffic-1-overview",
     "**Обзор аварийности на дорогах России.** Источник — набор «ДТП в России» (Госавтоинспекция, проект "
     "«Карта ДТП»), численность населения — Росстат. Показатели на 100 тыс. жителей позволяют сравнивать "
     "субъекты разного размера; тяжесть — число погибших на 100 пострадавших. Фильтры: федеральный округ, год.",
     [
         [(big_number("ДТП", "mv_accident_month", "SUM(accidents)", "ДТП", ",.0f"), 3, 24),
          (big_number("Погибло", "mv_accident_month", "SUM(dead)", "Погибло", ",.0f"), 3, 24),
          (big_number("Ранено", "mv_accident_month", "SUM(injured)", "Ранено", ",.0f"), 3, 24),
          (big_number("Доля ДТП с погибшими, %", "mv_accident_month", FATAL_PCT, "Доля, %", ",.1f"), 3, 24)],
         [(line("ДТП по месяцам", "mv_accident_month", "month_start", "SUM(accidents)", "ДТП"), 8, 50),
          (bar("ДТП по группам видов", "mv_accident_month", "type_group", "SUM(accidents)", "ДТП",
               horizontal=True, fmt=",.0f"), 4, 50)],
         [(bar("Погибшие по годам", "mv_accident_month", "year", "SUM(dead)", "Погибло", fmt=",.0f",
               order="year"), 6, 50),
          (bar("Погибших на 100 тыс. жителей по федеральным округам", "mv_region_year", "federal_district",
               PER100K.format(m="dead"), "Погибших на 100 тыс.", horizontal=True), 6, 50)],
         [(table("Субъекты РФ: относительные показатели", "mv_region_year", ["region_name", "federal_district"],
                 [("SUM(accidents)", "ДТП"), ("SUM(dead)", "Погибло"),
                  (PER100K.format(m="accidents"), "ДТП на 100 тыс."),
                  (PER100K.format(m="dead"), "Погибших на 100 тыс.", ",.1f"), (SEVERITY, "Тяжесть", ",.1f")],
                 "Погибших на 100 тыс.", limit=100,
                 filters=[sql_filter("population IS NOT NULL")]), 12, 60)],
     ]),
    ("2. Время и условия ДТП", "traffic-2-conditions",
     "**Когда и в каких условиях ДТП тяжелее.** Тепловая карта — число ДТП по дню недели и часу. "
     "Доля ДТП с погибшими по освещённости, погоде, месту и типу дня показывает условия повышенного риска. "
     "Недостатки дороги и объекты рядом — по мостам группы: одно ДТП может иметь несколько признаков.",
     [
         [(heatmap("ДТП по дням недели и часам", "mv_time_pattern", "hour",
                   x_expr(WEEKDAY, "День недели"), "SUM(accidents)",
                   "ДТП", ",.0f"), 8, 55),
          (bar("Доля ДТП с погибшими по времени суток, %", "mv_time_pattern", "part_of_day", FATAL_PCT,
               "Доля, %", order=order_case("part_of_day", ["Утро", "День", "Вечер", "Ночь"])), 4, 55)],
         [(bar("Доля ДТП с погибшими по освещённости, %", "mv_conditions", "light", FATAL_PCT, "Доля, %",
               horizontal=True), 6, 50),
          (bar("Доля ДТП с погибшими по погоде, %", "mv_conditions", "weather_group", FATAL_PCT, "Доля, %",
               horizontal=True), 6, 50)],
         [(bar("Тяжесть по типу дня (погибших на 100 пострадавших)", "mv_time_pattern", "day_type", SEVERITY,
               "Тяжесть", horizontal=True, order=order_case("day_type", ["Рабочий", "Предпраздничный", "Выходной",
                                                         "Праздничный"])), 4, 50),
          (bar("Доля ДТП с погибшими: трасса и населённый пункт, %", "mv_conditions",
               x_expr(ROAD_PLACE, "Место ДТП"), FATAL_PCT, "Доля, %", order="CASE WHEN is_road_km THEN 1 ELSE 0 END"),
           4, 50),
          (bar("Доля ДТП с погибшими по группам видов, %", "mv_conditions", "type_group", FATAL_PCT, "Доля, %",
               horizontal=True), 4, 50)],
         [(bar("Недостатки дороги в местах ДТП", "mv_road_factors", "road_factor", "SUM(accidents)", "ДТП",
               limit=15, horizontal=True, fmt=",.0f",
               filters=[sql_filter("factor_class <> 'Не установлены'")]), 6, 60),
          (bar("Объекты рядом с местом ДТП", "mv_nearby_objects", "nearby_object", "SUM(accidents)", "ДТП",
               limit=15, horizontal=True, fmt=",.0f"), 6, 60)],
     ]),
    ("3. Участники и транспортные средства", "traffic-3-participants",
     "**Кто пострадал и кто виноват.** Последствия по категориям участников, нарушения ПДД (участник может "
     "совершить несколько нарушений), стаж водителей, типы и возраст транспортных средств.",
     [
         [(bar("Последствия по категориям участников, % участников", "mv_participants", "role_group",
               "SUM(persons)", "Человек", groupby=["outcome"], stack=True, percent=True, horizontal=True), 6, 55),
          (bar("Погибшие по категориям участников", "mv_participants", "role_group", "SUM(dead)", "Погибло",
               horizontal=True, fmt=",.0f"), 6, 55)],
         [(bar("Нарушения ПДД — участники", "mv_violations", "violation", "SUM(persons)", "Человек", limit=15,
               horizontal=True, fmt=",.0f"), 7, 60),
          (bar("Группы нарушений", "mv_violations", "violation_class", "SUM(persons)", "Человек",
               horizontal=True, fmt=",.0f"), 5, 60)],
         [(bar("Водители: доля погибших и раненых по стажу, %", "mv_participants", "experience_band",
               "100.0 * (SUM(dead) + SUM(injured)) / NULLIF(SUM(persons), 0)", "Пострадавших, %",
               filters=[sql_filter("role_group = 'Водитель'")], order=order_num("experience_band")), 6, 50),
          (bar("Погибших на 100 ТС по типам ТС", "mv_vehicles", "category_group",
               "100.0 * SUM(dead) / NULLIF(SUM(vehicles), 0)", "Погибших на 100 ТС", horizontal=True), 6, 50)],
         [(bar("ТС в ДТП по возрасту", "mv_vehicles", "age_band", "SUM(vehicles)", "ТС", fmt=",.0f",
               order=order_num("age_band")), 6, 50),
          (table("Марки ТС", "mv_vehicles", ["brand"], [("SUM(vehicles)", "ТС"), ("SUM(dead)", "Погибло"),
                 ("100.0 * SUM(dead) / NULLIF(SUM(vehicles), 0)", "Погибших на 100 ТС", ",.1f")], "ТС", limit=30), 6, 50)],
     ]),
    ("4. Очаги аварийности", "traffic-4-hotspots",
     "**Места концентрации ДТП** за последние три полных года и текущий год: ячейки сетки около 500 × 500 м, "
     "в которых произошло пять ДТП и более. Размер точки — число ДТП. Таблица — приоритет для обустройства "
     "участков (освещение, переходы, ограждения).",
     [
         [(scatter_map("Карта очагов аварийности", "mv_hotspots"), 12, 90)],
         [(raw_table("Очаги с наибольшим числом погибших", "mv_hotspots",
                     ["region_name", "typical_address", "accidents", "dead", "injured", "pedestrian_hits"],
                     "dead", limit=200), 8, 70),
          (bar("Очагов по субъектам", "mv_hotspots", "region_name", "COUNT(*)", "Очагов", limit=20,
               horizontal=True, fmt=",.0f"), 4, 70)],
     ]),
    ("5. Риск гибели в ДТП (модель МО)", "traffic-5-risk",
     "**Модель машинного обучения** (градиентный бустинг LightGBM) оценивает вероятность гибели людей в ДТП "
     "по условиям, известным без учёта последствий: место, время, освещённость, вид ДТП, участники, нарушения. "
     "Модель переобучается после каждой загрузки; проверка — на последнем годе (данные, не участвовавшие в "
     "обучении). Субъекты, где фактическая доля ДТП с погибшими выше прогноза, требуют разбора причин "
     "(доступность медицинской помощи, контроль скорости).",
     [
         [(big_number("ROC-AUC (тест)", "ml_model_run", "MAX(roc_auc) FILTER (WHERE is_current)", "ROC-AUC", ",.3f"), 4, 24),
          (big_number("PR-AUC (тест)", "ml_model_run", "MAX(pr_auc) FILTER (WHERE is_current)", "PR-AUC", ",.3f"), 4, 24),
          (big_number("ДТП с прогнозом высокого риска", "ml_accident_risk",
                      "COUNT(*) FILTER (WHERE risk_band IN ('Высокий', 'Очень высокий'))", "ДТП", ",.0f"), 4, 24)],
         [(bar("Важность факторов модели", "v_feature_importance", "feature", "SUM(importance)", "Важность",
               limit=15, horizontal=True, fmt=",.3f"), 6, 60),
          (bar("Фактическая доля ДТП с погибшими по уровню прогноза, %", "ml_accident_risk", "risk_band",
               "100.0 * AVG(is_fatal::int)", "Факт, %",
               order=order_case("risk_band", ["Низкий", "Средний", "Высокий", "Очень высокий"])), 6, 60)],
         [(table("Субъекты: прогноз и факт доли ДТП с погибшими", "v_risk_region",
                 ["region_name", "federal_district"],
                 [("SUM(accidents)", "ДТП"), ("AVG(predicted_fatal_pct)", "Прогноз, %", ",.1f"),
                  ("AVG(actual_fatal_pct)", "Факт, %", ",.1f"),
                  ("AVG(actual_fatal_pct) - AVG(predicted_fatal_pct)", "Факт − прогноз, п. п.", "+,.1f")],
                 "Факт − прогноз, п. п.", limit=100), 12, 60)],
     ]),
]

FILTERS = [("Федеральный округ", "federal_district"), ("Год", "year")]


# ---------------------------------------------------------------- сборка доски
def build_dashboard(api, ds_ids, ds_cols, title, slug, description, rows):
    for old in api.find("dashboard", "slug", slug):
        for chart in api.call("GET", f"dashboard/{old['id']}/charts")["result"]:
            api.call("DELETE", f"chart/{chart['id']}")
        api.call("DELETE", f"dashboard/{old['id']}")
    dash_id = api.call("POST", "dashboard/", json={"dashboard_title": title, "slug": slug,
                                                   "published": True})["id"]

    layout = {"DASHBOARD_VERSION_KEY": "v2",
              "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
              "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
              "HEADER_ID": {"type": "HEADER", "id": "HEADER_ID", "meta": {"text": title}}}
    chart_cols = {}

    def add_row(items):
        row_id = f"ROW-{uuid.uuid4().hex[:10]}"
        layout["GRID_ID"]["children"].append(row_id)
        layout[row_id] = {"type": "ROW", "id": row_id, "children": [], "parents": ["ROOT_ID", "GRID_ID"],
                          "meta": {"background": "BACKGROUND_TRANSPARENT"}}
        for item, width, height in items:
            if "markdown" in item:
                el_id, el = f"MARKDOWN-{uuid.uuid4().hex[:10]}", {
                    "type": "MARKDOWN", "meta": {"code": item["markdown"], "width": width, "height": height}}
            else:
                params = {"viz_type": item["viz"], "datasource": f"{ds_ids[item['dataset']]}__table",
                          **item["params"]}
                chart_id = api.call("POST", "chart/", json={
                    "slice_name": item["title"], "viz_type": item["viz"], "datasource_id": ds_ids[item["dataset"]],
                    "datasource_type": "table", "params": json.dumps(params, ensure_ascii=False),
                    "dashboards": [dash_id]})["id"]
                chart_cols[chart_id] = ds_cols[item["dataset"]]
                el_id, el = f"CHART-{uuid.uuid4().hex[:10]}", {
                    "type": "CHART", "meta": {"chartId": chart_id, "width": width, "height": height,
                                              "sliceName": item["title"]}}
            layout[el_id] = {"id": el_id, "children": [], "parents": ["ROOT_ID", "GRID_ID", row_id], **el}
            layout[row_id]["children"].append(el_id)

    add_row([(markdown(description), 12, 14)])
    for row in rows:
        add_row(row)

    # Фильтры доски: применяются только к графикам, в наборах данных которых есть такой столбец.
    native_filters = []
    for name, column in FILTERS:
        in_scope = [cid for cid, cols in chart_cols.items() if column in cols]
        if not in_scope:
            continue
        target_ds = next(ds_ids[item["dataset"]] for row in rows for item, _, _ in row
                         if "dataset" in item and column in ds_cols[item["dataset"]])
        native_filters.append({
            "id": f"NATIVE_FILTER-{uuid.uuid4().hex[:10]}", "name": name, "filterType": "filter_select",
            "targets": [{"datasetId": target_ds, "column": {"name": column}}],
            "defaultDataMask": {"extraFormData": {}, "filterState": {}, "ownState": {}},
            "cascadeParentIds": [], "type": "NATIVE_FILTER", "description": "",
            "scope": {"rootPath": ["ROOT_ID"], "excluded": [c for c in chart_cols if c not in in_scope]},
            "chartsInScope": in_scope, "tabsInScope": [],
            "controlValues": {"enableEmptyFilter": False, "defaultToFirstItem": False, "multiSelect": True,
                              "searchAllOptions": False, "inverseSelection": False}})
    metadata = {"native_filter_configuration": native_filters, "color_scheme": "supersetColors",
                "cross_filters_enabled": True, "refresh_frequency": 0, "expanded_slices": {},
                "label_colors": {}, "shared_label_colors": [], "timed_refresh_immune_slices": [],
                "chart_configuration": {}, "positions": layout}
    api.call("PUT", f"dashboard/{dash_id}", json={
        "position_json": json.dumps(layout, ensure_ascii=False),
        "json_metadata": json.dumps(metadata, ensure_ascii=False)})
    return dash_id, len(chart_cols)


if __name__ == "__main__":
    api = Superset()
    ds_ids, ds_cols = ensure_datasets(api)
    # Главная страница Superset сортирует доски по времени изменения, поэтому доски создаются в обратном порядке.
    report = []
    for title, slug, description, rows in reversed(DASHBOARDS):
        dash_id, charts = build_dashboard(api, ds_ids, ds_cols, title, slug, description, rows)
        report.append(f"{title}: {charts} графиков -> {PUBLIC_URL}/superset/dashboard/{slug}/")
    print("\n".join(reversed(report)))
