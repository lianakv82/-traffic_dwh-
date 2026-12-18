"""Схемы проекта в формате draw.io (docs/diagrams/drawio/*.drawio) и их выгрузка в PNG (docs/diagrams/*.png).

  source_erd        — исходные данные: три файла набора ДТП и внешние справочники;
  dwh_star_*        — ER-диаграммы хранилища «звездой» (по одной на таблицу фактов), строятся по каталогу PostgreSQL;
  dwh_star_*_full   — те же звёзды со всеми столбцами измерений (приложение);
  dwh_erd           — обзор «созвездия фактов» Кимбалла: три звезды и общие измерения;
  dwh_layers        — слои хранилища raw → stg → dwh → mart и технологии;
  dag_etl           — граф задач DAG Airflow traffic_dwh_etl;
  infra             — инфраструктура развёртывания (облако, контейнеры, резервные копии, CI/CD);
  bp_asis_tobe      — бизнес-процесс работы с данными о ДТП: как есть и как будет;
  use_cases         — варианты использования системы.

Файлы .drawio открываются и правятся в draw.io (diagrams.net). PNG выгружаются консольной версией draw.io;
без графического сеанса — через xvfb-run. Запуск: python scripts/gen_diagrams.py [имя …]
"""
import html
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

OUT = BASE / "docs/diagrams"
SRC = OUT / "drawio"
FONT = "Arial"
C = {"blue": "#257de0", "blue_l": "#dcebfb", "orange": "#f47230", "orange_l": "#fde4d6", "aqua": "#00b894",
     "aqua_l": "#d4f4ec", "yellow_l": "#fdf0cf", "gray": "#666666", "gray_l": "#f2f2f2", "violet_l": "#e6e0fb",
     "red_l": "#fbe3e3", "line": "#8a8a8a"}
BOX = (f"rounded=1;whiteSpace=wrap;html=1;fontFamily={FONT};fontSize=12;strokeColor=#999999;arcSize=12;"
       "fillColor={fill};")
FLOW = (f"html=1;endArrow=block;endFill=1;strokeColor=#777777;fontFamily={FONT};fontSize=11;"
        "edgeStyle=orthogonalEdgeStyle;rounded=1;labelBackgroundColor=#ffffff;")
STRAIGHT = f"html=1;endArrow=block;endFill=1;strokeColor=#777777;fontFamily={FONT};fontSize=11;labelBackgroundColor=#ffffff;"
ER = (f"html=1;rounded=0;strokeColor={C['line']};endFill=0;startFill=0;startArrow=ERmany;endArrow=ERmandOne;"
      "startSize=10;endSize=10;")


def t(s: str) -> str:
    """Обычный текст → HTML-подпись draw.io (с переводами строк)."""
    return "<br>".join(html.escape(x) for x in s.split("\n"))


def b(title: str, body: str = "") -> str:
    """Подпись «жирный заголовок + текст помельче»."""
    return f"<b>{t(title)}</b>" + (f'<br><font style="font-size:11px">{t(body)}</font>' if body else "")


# ------------------------------------------------------------------ модель диаграммы draw.io
class Diagram:
    def __init__(self, name: str):
        self.name, self.cells, self.n = name, [], 0

    def _id(self) -> str:
        self.n += 1
        return f"c{self.n}"

    def vertex(self, x, y, w, h, label, style, parent="1", cid=None) -> str:
        cid = cid or self._id()
        self.cells.append(f'<mxCell id="{cid}" value={quoteattr(label)} style={quoteattr(style)} vertex="1" '
                          f'parent="{parent}"><mxGeometry x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" '
                          f'as="geometry"/></mxCell>')
        return cid

    def box(self, x, y, w, h, label, fill, extra="") -> str:
        return self.vertex(x, y, w, h, label, BOX.format(fill=fill) + extra)

    def frame(self, x, y, w, h, label, color, dashed=False, fill="none") -> str:
        """Рамка-группа с подписью сверху слева (кластер, зона, дорожка процесса)."""
        style = (f"rounded=1;arcSize=3;whiteSpace=wrap;html=1;fontFamily={FONT};fontSize=13;fillColor={fill};"
                 f"strokeColor={color};verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;"
                 + ("dashed=1;" if dashed else "") + "strokeWidth=1.5;")
        return self.vertex(x, y, w, h, f"<b>{t(label)}</b>", style)

    def edge(self, src, dst, label="", style=FLOW, points=()) -> str:
        """Связь; points — промежуточные точки маршрута (для обхода блоков)."""
        cid = self._id()
        pts = ('<Array as="points">' + "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in points) + "</Array>"
               if points else "")
        self.cells.append(f'<mxCell id="{cid}" value={quoteattr(t(label))} style={quoteattr(style)} edge="1" '
                          f'parent="1" source="{src}" target="{dst}"><mxGeometry relative="1" as="geometry">{pts}'
                          '</mxGeometry></mxCell>')
        return cid

    def save(self) -> Path:
        SRC.mkdir(parents=True, exist_ok=True)
        xml = ('<mxfile host="drawio" type="device"><diagram id="d" name=' + quoteattr(self.name) + '>'
               '<mxGraphModel grid="1" gridSize="10" guides="1" page="0" background="#ffffff"><root>'
               '<mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(self.cells) +
               '</root></mxGraphModel></diagram></mxfile>')
        path = SRC / f"{self.name}.drawio"
        path.write_text(xml, encoding="utf-8")
        export_png(path, OUT / f"{self.name}.png")
        return path


def export_png(src: Path, dst: Path) -> None:
    """Выгрузка PNG консольной draw.io."""
    cmd = ["drawio", "-x", "-f", "png", "-s", "2", "-b", "16", "-o", str(dst), str(src), "--no-sandbox",
           "--disable-gpu"]
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY") and shutil.which("xvfb-run"):
        cmd = ["xvfb-run", "-a", *cmd]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("→", dst)


# ------------------------------------------------------------------ таблица ER-диаграммы
ROW_H, HEAD_H = 20, 28


def text_w(s: str, size=11) -> float:
    """Оценка ширины строки Arial в пикселях (кириллица и прописные шире)."""
    return sum(0.68 if (c.isupper() or "а" <= c.lower() <= "я") else 0.56 for c in s) * size + 4


def table_size(name, rows):
    name_w = max((text_w(c) for _, c, _ in rows), default=60)
    type_w = max((text_w(ty, 10) for _, _, ty in rows), default=30)
    w = max(text_w(name, 12) * 1.12 + 30, 32 + name_w + 14 + type_w + 8)
    return math.ceil(w / 10) * 10, HEAD_H + len(rows) * ROW_H + 4


def er_table(d: Diagram, cx, cy, name, rows, fill, stroke=C["line"], stroke_w=1) -> str:
    """Таблица (заголовок + строки «ключ | столбец | тип») с центром в (cx, cy)."""
    w, h = table_size(name, rows)
    type_w = max((text_w(ty, 10) for _, _, ty in rows), default=30) + 10
    tid = d.vertex(cx - w / 2, cy - h / 2, w, h, f"<b>{html.escape(name)}</b>",
                   f"swimlane;html=1;startSize={HEAD_H};fillColor={fill};swimlaneFillColor=#ffffff;"
                   f"strokeColor={stroke};strokeWidth={stroke_w};fontFamily={FONT};fontSize=12;rounded=0;"
                   "collapsible=0;container=1;")
    cell = f"text;html=1;strokeColor=none;fillColor=none;verticalAlign=middle;fontFamily={FONT};overflow=hidden;"
    for i, (k, c, ty) in enumerate(rows):
        y = HEAD_H + i * ROW_H + 2
        if k:
            color = C["orange"] if k == "PK" else C["blue"]
            d.vertex(4, y, 28, ROW_H, f"<b>{k}</b>", cell + f"align=left;fontSize=9;fontColor={color};", tid)
        d.vertex(30, y, w - 34, ROW_H, html.escape(c), cell + "align=left;fontSize=11;", tid)
        if ty:
            d.vertex(w - 6 - type_w, y, type_w, ROW_H, html.escape(ty), cell + f"align=right;fontSize=10;fontColor={C['gray']};",
                     tid)
    return tid


# ------------------------------------------------------------------ схема источника
def source_erd():
    acc = [("PK", "id", "bigint"), ("", "category", "вид ДТП"), ("", "region / oktmo", "субъект, ОКТМО"),
           ("", "county", "район"), ("", "address", "адрес"), ("", "latitude, longitude", "координаты"),
           ("", "datetime", "дата и время"), ("", "light", "освещённость"), ("", "weather", "погода (список)"),
           ("", "road_conditions", "недостатки УДС (список)"), ("", "nearby", "объекты рядом (список)"),
           ("", "participant_categories", "категории (список)"), ("", "severity", "тяжесть"),
           ("", "dead_count, injured_count", "погибло, ранено"), ("", "participants_count", "участников"),
           ("", "removed_from_source", "дата удаления")]
    veh = [("PK", "vehicle_id", "текст"), ("FK", "accident_id", "→ accidents"), ("", "category", "тип ТС"),
           ("", "brand, model", "марка, модель"), ("", "color", "цвет"), ("", "year", "год выпуска")]
    par = [("PK", "participant_id", "текст"), ("FK", "accident_id", "→ accidents"), ("FK", "vehicle_id", "→ vehicles"),
           ("", "role", "роль"), ("", "gender", "пол"), ("", "violations", "нарушения ПДД (список)"),
           ("", "health_status", "последствия"), ("", "years_of_driving_experience", "стаж")]
    pop = [("PK", "субъект РФ", "название"), ("", "федеральный округ", ""),
           ("", "население 2022–2024", "всего, город, село")]
    cal = [("PK", "year", "год"), ("", "months[].days", "нерабочие и предпраздничные дни")]
    d = Diagram("source_erd")
    d.frame(0, 0, 980, 440, "Набор «ДТП в России» (tochno.st): CSV UTF-8 по 86 субъектам, обновление раз в месяц",
            C["blue"], dashed=True)
    a = er_table(d, 215, 240, "accidents — ДТП (1,76 млн)", acc, C["blue_l"])
    v = er_table(d, 745, 125, "vehicles — ТС (2,91 млн)", veh, C["blue_l"])
    p = er_table(d, 745, 345, "participants — участники (4,44 млн)", par, C["blue_l"])
    d.frame(0, 520, 980, 170, "Внешние источники, добавленные автором", C["aqua"], dashed=True)
    pp = er_table(d, 230, 615, "Росстат: численность населения (XLS)", pop, C["aqua_l"])
    cc = er_table(d, 720, 605, "Производственный календарь (HTTP API, JSON)", cal, C["aqua_l"])
    d.edge(v, a, "N : 1", ER + "labelBackgroundColor=#ffffff;fontSize=10;")
    d.edge(p, a, "N : 1", ER + "labelBackgroundColor=#ffffff;fontSize=10;")
    d.edge(p, v, "N : 0..1", ER.replace("ERmandOne", "ERzeroToOne") + "labelBackgroundColor=#ffffff;fontSize=10;")
    d.edge(pp, a, "по названию субъекта", STRAIGHT + "dashed=1;")
    d.edge(cc, a, "по дате", STRAIGHT + "dashed=1;")
    d.save()


# ------------------------------------------------------------------ ER-диаграммы хранилища (по каталогу БД)
def load_catalog():
    from etl.db import cursor
    with cursor() as cur:
        cur.execute("""
            SELECT c.table_name, c.column_name, c.data_type,
                   EXISTS (SELECT 1 FROM information_schema.key_column_usage k
                           JOIN information_schema.table_constraints tc USING (constraint_schema, constraint_name)
                           WHERE tc.constraint_type = 'PRIMARY KEY' AND k.table_schema = 'dwh'
                             AND k.table_name = c.table_name AND k.column_name = c.column_name) AS pk
            FROM information_schema.columns c
            JOIN pg_class pc ON pc.relname = c.table_name
            JOIN pg_namespace n ON n.oid = pc.relnamespace AND n.nspname = 'dwh'
            WHERE c.table_schema = 'dwh' AND NOT pc.relispartition AND pc.relkind IN ('r', 'p')
            ORDER BY c.table_name, c.ordinal_position""")
        cols = cur.fetchall()
        cur.execute("""
            SELECT DISTINCT cl.relname, a.attname, rf.relname
            FROM pg_constraint co
            JOIN pg_class cl ON cl.oid = co.conrelid JOIN pg_namespace n ON n.oid = cl.relnamespace
            JOIN pg_class rf ON rf.oid = co.confrelid
            JOIN pg_attribute a ON a.attrelid = co.conrelid AND a.attnum = ANY (co.conkey)
            WHERE co.contype = 'f' AND n.nspname = 'dwh' AND NOT cl.relispartition""")
        fks = cur.fetchall()
    fk_cols = {(tb, c) for tb, c, _ in fks}
    tables = {}
    short = {"integer": "int", "smallint": "smallint", "bigint": "bigint", "text": "text", "boolean": "bool",
             "numeric": "numeric", "date": "date", "timestamp with time zone": "timestamptz"}
    for tb, c, typ, pk in cols:
        tables.setdefault(tb, []).append(("PK" if pk else ("FK" if (tb, c) in fk_cols else ""), c, short.get(typ, typ)))
    return tables, fks


def rows_of(cols, limit):
    """Ключи + атрибуты (технические столбцы загрузки опускаются); limit — сколько атрибутов показать."""
    keys = [x for x in cols if x[0]]
    attrs = [x for x in cols if not x[0] and x[1] not in ("batch_id", "loaded_at", "updated_at")]
    if limit is None or len(attrs) <= limit:
        return keys + attrs
    return keys + attrs[:limit] + [("", f"… ещё {len(attrs) - limit}", "")]


def overlaps(r, placed, gap=26):
    x, y, w, h = r
    return any(abs(x - px) * 2 < w + pw + 2 * gap and abs(y - py) * 2 < h + ph + 2 * gap for px, py, pw, ph in placed)


def star(fact, tables, fks, limit, suffix=""):
    """Звезда: факт в центре, измерения на эллипсе вокруг; мосты и элементы групп — дальше по тому же лучу."""
    dims = sorted({r for tb, _, r in fks if tb == fact},
                  key=lambda x: (x not in ("dim_date", "dim_time", "dim_region"), x))
    bridge_for = {}
    for tb, _, r in fks:
        if tb.startswith("bridge") and r in dims:
            bridge_for[r] = (tb, next(rr for tt, _, rr in fks if tt == tb and rr != r))
    rows = {x: rows_of(tables[x], None if x == fact else limit) for x in dims + [fact]}
    for bt, leaf in bridge_for.values():
        rows[bt], rows[leaf] = rows_of(tables[bt], None), rows_of(tables[leaf], limit)
    size = {x: table_size(x, r) for x, r in rows.items()}
    angles = {x: math.pi / 2 - 2 * math.pi * i / len(dims) for i, x in enumerate(dims)}

    # Радиус эллипса — наименьший, при котором таблицы не пересекаются.
    s = 200
    while True:
        fw, fh = size[fact]
        placed = [(0, 0, fw, fh)]
        pos, ok = {}, True
        for x in dims:
            r = (s * 1.25 * math.cos(angles[x]), -s * math.sin(angles[x]), *size[x])
            if overlaps(r, placed):
                ok = False
                break
            placed.append(r)
            pos[x] = r[:2]
        if ok:
            break
        s += 10
    # Мосты и элементы групп: сдвигаются по лучу, пока не найдут свободное место.
    for grp, (bt, leaf) in bridge_for.items():
        a = angles[grp]
        prev = grp
        for tb in (bt, leaf):
            k = 60
            px, py = pos[prev]
            while True:
                r = (px + k * 1.25 * math.cos(a), py - k * math.sin(a), *size[tb])
                if not overlaps(r, placed):
                    break
                k += 10
            placed.append(r)
            pos[tb] = r[:2]
            prev = tb

    d = Diagram(f"dwh_star_{fact.removeprefix('fact_')}{suffix}")
    ids = {fact: er_table(d, 0, 0, fact, rows[fact], C["orange_l"], C["orange"], 2)}
    for x in dims:
        ids[x] = er_table(d, *pos[x], x, rows[x], C["blue_l"])
    for bt, leaf in bridge_for.values():
        ids[bt] = er_table(d, *pos[bt], bt, rows[bt], C["yellow_l"])
        ids[leaf] = er_table(d, *pos[leaf], leaf, rows[leaf], C["blue_l"])
    for tb, _, r in fks:
        if tb in ids and r in ids:
            d.edge(ids[tb], ids[r], "", ER + ("dashed=1;" if tb.startswith("bridge") else "strokeWidth=1.3;"))
    d.save()


def constellation(tables, fks):
    """Обзор «созвездия»: три факта; общие (согласованные) измерения — между ними, выделены синей рамкой."""
    k = 58                                              # условная единица раскладки → пиксели
    facts = {"fact_accident": (0, 0), "fact_participant": (13, 5.5), "fact_vehicle": (13, -5.5)}
    shared = {"dim_date": (6.5, -2.8), "dim_region": (6.5, 0), "dim_time": (6.5, 2.8),
              "dim_accident_type": (7.2, -7.8)}
    own = {f: sorted({r for tb, _, r in fks if tb == f} - set(shared)) for f in facts}
    pos = dict(facts) | dict(shared)
    spans = {"fact_accident": (100, 260, 6.0), "fact_participant": (-170, -10, 5.2), "fact_vehicle": (-5, 85, 4.8)}
    for f, ds in own.items():
        a0, a1, r = spans[f]
        for i, x in enumerate(ds):
            a = math.radians(a0 + (a1 - a0) * (i + 0.5) / max(len(ds), 1))
            pos[x] = (facts[f][0] + r * math.cos(a), facts[f][1] - r * math.sin(a))
    for tb, _, r in fks:
        if tb.startswith("bridge"):
            grp = next(rr for tt, _, rr in fks if tt == tb and rr in pos)
            f = next(ff for ff in facts if grp in own[ff])
            vx, vy = pos[grp][0] - facts[f][0], pos[grp][1] - facts[f][1]
            n = math.hypot(vx, vy)
            pos[tb] = (facts[f][0] + vx * (1 + 3.0 / n), facts[f][1] + vy * (1 + 3.0 / n))
            leaf = next(rr for tt, _, rr in fks if tt == tb and rr != grp)
            pos[leaf] = (facts[f][0] + vx * (1 + 6.0 / n), facts[f][1] + vy * (1 + 6.0 / n))
    d = Diagram("dwh_erd")
    ids = {}
    for x, (px, py) in pos.items():
        is_fact = x.startswith("fact")
        w, h = (text_w(x, 18) + 50, 52) if is_fact else (text_w(x, 14) + 30, 36)
        fill = C["orange_l"] if is_fact else (C["yellow_l"] if x.startswith("bridge") else C["blue_l"])
        stroke = (C["orange"], 2) if is_fact else ((C["blue"], 3) if x in shared else ("#8a8a8a", 1))
        label = f"<b>{x}</b>" if is_fact or x in shared else x
        ids[x] = d.box(px * k - w / 2, py * k - h / 2, w, h, label, fill,
                       f"strokeColor={stroke[0]};strokeWidth={stroke[1]};fontSize={18 if is_fact else 14};")
    for tb, _, r in fks:
        if tb in ids and r in ids:
            d.edge(ids[tb], ids[r], "", ER + ("strokeWidth=1.3;" if tb.startswith("fact") else "dashed=1;"))
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    d.vertex(min(xs) * k, (max(ys) + 1.2) * k, (max(xs) - min(xs)) * k, 30,
             t("Синяя рамка — общие (согласованные) измерения, связывающие три звезды; "
               "пунктир — группы и мосты многозначных признаков"),
             f"text;html=1;align=center;fontFamily={FONT};fontSize=14;fontColor={C['gray']};")
    d.save()


def dwh_erd():
    tables, fks = load_catalog()
    for fact in [tb for tb in tables if tb.startswith("fact")]:
        star(fact, tables, fks, limit=3)
        star(fact, tables, fks, limit=None, suffix="_full")
    constellation(tables, fks)


# ------------------------------------------------------------------ слои хранилища
def dwh_layers():
    d = Diagram("dwh_layers")
    layers = [("Источники", "Набор ДТП: CSV по субъектам, ¼ набора (~630 МБ) в сутки\nРосстат: XLS населения\n"
               "xmlcalendar.ru: JSON API", C["gray_l"]),
              ("raw — сырой слой", "файловое хранилище data/landing/<дата>/ (в облаке — Object Storage)\n"
               "файлы «как есть», хранение 30 дней; реестр файлов и MD5 — meta.source_file", C["violet_l"]),
              ("stg — промежуточный слой", "PostgreSQL, UNLOGGED-таблицы, текстовые поля, COPY потоком\n"
               "представления v_*: типы, очистка, дедупликация; только текущий пакет", C["yellow_l"]),
              ("dwh — чистый слой (Кимбалл)", "PostgreSQL, «созвездие фактов»: 3 факта (секции по годам)\n"
               "20 измерений, 3 моста многозначных признаков; суррогатные ключи",
               C["blue_l"]),
              ("mart — слой витрин", "10 материализованных представлений, результаты модели МО (ml_*)\n"
               "роль bi_reader — только чтение", C["aqua_l"]),
              ("Потребители", "Apache Superset: 5 досок; SQL Lab для аналитиков\nмодель МО → прогноз риска",
               C["orange_l"])]
    labels = ["приём пакета", "COPY", "SQL: измерения, факты", "REFRESH", ""]
    ids = [d.box(0, i * 130, 520, 86, b(title, body), fill) for i, (title, body, fill) in enumerate(layers)]
    for i in range(len(ids) - 1):
        d.edge(ids[i], ids[i + 1], labels[i], STRAIGHT)
    af = d.box(620, 250, 280, 230, b("Apache Airflow", "DAG traffic_dwh_etl\nежедневно 05:00 МСК\n\n"
                                                    "приём пакета → stg → dwh → mart,\nпроверки качества,\n"
                                                    "переобучение модели МО"),
               "#ffffff", f"dashed=1;strokeColor={C['blue']};strokeWidth=1.5;")
    for i in (1, 2, 3, 4):
        d.edge(af, ids[i], "", STRAIGHT + f"dashed=1;endArrow=none;strokeColor={C['blue']};exitX=0;"
               f"exitY={0.1 + (i - 1) * 0.8 / 3:.2f};entryX=1;entryY=0.5;")
    d.vertex(620, 670, 280, 70, b("meta", "журнал загрузок, пакеты,\nфайлы, миграции схемы"),
             f"shape=note;whiteSpace=wrap;html=1;fontFamily={FONT};fontSize=12;strokeColor=#999999;"
             "fillColor=#ffffff;size=14;")
    d.save()


# ------------------------------------------------------------------ DAG
def dag_etl():
    tasks = {"build_references": ("Справочник регионов\n(XLS Росстата)", C["aqua_l"], 0, 0),
             "receive_package": ("Приём суточного\nпакета (raw)", C["violet_l"], 0, 1),
             "load_references": ("Загрузка справочников\nи календаря (API)", C["aqua_l"], 1, 0),
             "load_stg": ("Загрузка в stg (COPY),\nпропуск неизменённых", C["yellow_l"], 1, 1),
             "dim_calendar_region": ("Календарь, регионы\n(SCD1)", C["blue_l"], 2, 0.5),
             "dim_accident": ("Измерения ДТП\nи мосты", C["blue_l"], 3, 0.5),
             "dim_participant_vehicle": ("Измерения участников\nи ТС, мост нарушений", C["blue_l"], 4, 0.5),
             "fact_accident": ("Факт ДТП", C["orange_l"], 5, 0.5),
             "fact_vehicle_participant": ("Факты ТС\nи участников", C["orange_l"], 1, 2.4),
             "quality_checks": ("Проверки качества\n(8 критичных)", C["red_l"], 2, 2.4),
             "refresh_marts": ("Обновление витрин\n(10 MV)", C["aqua_l"], 3, 2.4),
             "ml_risk_model": ("Модель МО: обучение,\nпрогноз риска", C["violet_l"], 4, 2.4),
             "finish_batch": ("Закрытие пакета,\nочистка stg", C["gray_l"], 5, 2.4)}
    d = Diagram("dag_etl")
    ids = {name: d.box(col * 230, row * 100, 190, 70, b(name, desc), fill)
           for name, (desc, fill, col, row) in tasks.items()}
    chain = [("build_references", "load_references"), ("receive_package", "load_stg"),
             ("load_references", "dim_calendar_region"), ("load_stg", "dim_calendar_region"),
             ("dim_calendar_region", "dim_accident"), ("dim_accident", "dim_participant_vehicle"),
             ("dim_participant_vehicle", "fact_accident"), ("fact_vehicle_participant", "quality_checks"),
             ("quality_checks", "refresh_marts"), ("refresh_marts", "ml_risk_model"), ("ml_risk_model", "finish_batch")]
    for s_, e_ in chain:
        d.edge(ids[s_], ids[e_])
    d.edge(ids["fact_accident"], ids["fact_vehicle_participant"], "",
           FLOW + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
    d.vertex(0, 320, 1340, 24, t("DAG traffic_dwh_etl: ежедневно в 02:00 UTC (05:00 МСК), не более одного запуска, "
                                 "2 повтора задачи при сбое"),
             f"text;html=1;align=left;fontFamily={FONT};fontSize=12;fontColor={C['gray']};")
    d.save()


# ------------------------------------------------------------------ инфраструктура
def infra():
    d = Diagram("infra")
    folder = "shape=folder;rounded=0;tabWidth=40;tabHeight=10;tabPosition=left;"
    d.frame(280, 0, 940, 520, "Yandex Cloud, зона ru-central1", C["blue"])
    vm = d.frame(300, 40, 680, 460, "ВМ Compute Cloud: 8 vCPU (Intel Ice Lake, 100 %), 32 ГБ ОЗУ, Ubuntu 24.04",
                 "#999999", fill="#f8fbff")
    users = d.box(0, 110, 220, 80, b("Пользователи", "аналитики, ГИБДД,\nорганы управления дорогами"), C["orange_l"])
    src = d.box(0, 380, 220, 80, b("Система-источник", "набор ДТП (CSV),\nРосстат, календарь API"), C["gray_l"])
    dev = d.box(0, 580, 220, 60, b("Разработчик", "Git, тег v*"), C["gray_l"])
    gh = d.box(300, 570, 320, 80, b("GitHub", "репозиторий; Actions: ruff, pytest,\nETL на выборке, проверка DAG, "
                                              "выкатка"), C["gray_l"])
    nginx = d.box(330, 110, 170, 80, b("Nginx", "HTTPS (Let's Encrypt),\nограничение по IP"), "#ffffff")
    sup = d.box(580, 80, 170, 70, b("Superset 6.1", "BI, 5 досок"), C["aqua_l"])
    af = d.box(580, 230, 170, 80, b("Airflow 2.10", "webserver + scheduler,\nLocalExecutor"), C["violet_l"])
    pg = d.vertex(810, 90, 150, 170, b("PostgreSQL 16", "stg · dwh · mart · meta\n+ служебные БД\nAirflow, Superset"),
                  f"shape=cylinder3;whiteSpace=wrap;html=1;boundedLbl=1;size=12;fontFamily={FONT};fontSize=12;"
                  f"fillColor={C['blue_l']};strokeColor=#999999;")
    hdd = d.box(580, 390, 170, 70, b("Сетевой HDD 200 ГБ", "слой raw (30 дней)"), C["gray_l"], folder)
    disk = d.box(810, 390, 150, 70, b("Сетевой SSD 500 ГБ", "данные PostgreSQL"), C["yellow_l"], folder)
    s3 = d.box(1020, 120, 180, 90, b("Object Storage", "резервные копии pg_dump,\nархив пакетов raw"), C["gray_l"],
               folder)
    lb = d.box(1020, 268, 180, 60, b("Lockbox", "секреты (.env)"), C["red_l"])
    d.edge(users, nginx, "HTTPS 443", FLOW + "exitX=1;exitY=0.5;entryX=0;entryY=0.5;")
    d.edge(nginx, sup, "", FLOW + "exitX=1;exitY=0.25;entryX=0;entryY=0.5;")
    d.edge(nginx, af, "только админ.", FLOW + "exitX=1;exitY=0.75;entryX=0;entryY=0.5;")
    d.edge(sup, pg, "bi_reader\n(только чтение)", FLOW + "exitX=1;exitY=0.5;entryX=0;entryY=0.25;")
    d.edge(af, pg, "ETL", FLOW + "exitX=1;exitY=0.3;entryX=0;entryY=0.75;")
    d.edge(pg, disk, "", STRAIGHT + "dashed=1;endArrow=none;")
    d.edge(src, hdd, "¼ набора в сутки", FLOW + "exitX=1;exitY=0.5;entryX=0;entryY=0.5;")
    d.edge(af, hdd, "", STRAIGHT + "dashed=1;endArrow=none;")
    d.edge(pg, s3, "ежесуточно\npg_dump", FLOW + "exitX=1;exitY=0.3;entryX=0;entryY=0.5;")
    d.edge(lb, af, "секреты", FLOW + "dashed=1;exitX=0;exitY=0.5;entryX=1;entryY=0.85;")
    d.edge(dev, gh)
    d.edge(gh, vm, "SSH: выкатка по тегу", FLOW + "exitX=0.5;exitY=0;entryX=0.25;entryY=1;")
    d.save()


# ------------------------------------------------------------------ бизнес-процесс: как есть / как будет
def bp_asis_tobe():
    d = Diagram("bp_asis_tobe")
    lanes = [("Регистрация ДТП", "#999999", True, C["gray_l"],
              ["ДТП с пострадавшими", "Наряд ДПС: схема,\nкарточка учёта ДТП", "Сведения о последствиях\n(30 суток)",
               "Публикация: сайт ГИБДД /\n«Карта ДТП» / tochno.st"]),
             ("Как есть: анализ вручную", C["orange"], False, C["orange_l"],
              ["Скачать файлы\nпо каждому субъекту", "Свести в Excel,\nразобрать списки",
               "Сопоставить с населением\nи календарём вручную", "Разовый отчёт,\nустаревает через месяц"]),
             ("Как будет: хранилище данных", C["blue"], False, C["blue_l"],
              ["Airflow: ежесуточный\nприём пакета", "stg → dwh: очистка, разбор\nсписков, справочники",
               "Проверки качества,\nвитрины", "Доски Superset\nи прогноз риска (МО)",
               "Решения: освещение,\nограждения, камеры"])]
    first, last = [], []
    for li, (title, color, dashed, fill, steps) in enumerate(lanes):
        y = li * 170
        d.frame(0, y, 1250, 140, title, color, dashed=dashed)
        ids = []
        for i, s_ in enumerate(steps):
            f = C["aqua_l"] if li == 2 and i == 4 else fill
            ids.append(d.box(20 + i * 245, y + 45, 200, 70, t(s_), f))
        for a_, b_ in zip(ids, ids[1:]):
            d.edge(a_, b_)
        first.append(ids[0])
        last.append(ids[-1])
    d.edge(last[0], first[1], "", FLOW + f"strokeColor={C['orange']};exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
    d.edge(last[0], first[2], "", FLOW + f"strokeColor={C['blue']};exitX=1;exitY=0.5;entryX=0.5;entryY=0;",
           points=[(1230, 80), (1230, 325), (120, 325)])
    d.save()


# ------------------------------------------------------------------ варианты использования
def use_cases():
    d = Diagram("use_cases")
    actor = (f"shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;html=1;outlineConnect=0;"
             f"fontFamily={FONT};fontSize=12;strokeColor=#555555;fillColor={C['orange_l']};")
    an = d.vertex(60, 120, 36, 70, "<b>Аналитик по безопасности<br>дорожного движения</b>", actor)
    rd = d.vertex(60, 420, 36, 70, "<b>Орган управления<br>дорогами / ГИБДД</b>", actor)
    adm = d.vertex(1080, 250, 36, 70, "<b>Администратор /<br>инженер данных</b>", actor)
    d.frame(260, 0, 720, 600, "Система: хранилище данных о ДТП", "#999999")
    uc = f"ellipse;whiteSpace=wrap;html=1;fontFamily={FONT};fontSize=12;fillColor={C['blue_l']};strokeColor=#999999;"
    left = ["Сравнение субъектов\nна 100 тыс. жителей", "Условия и время\nтяжёлых ДТП",
            "Произвольные запросы\n(SQL Lab, только чтение)", "Просмотр досок,\nфильтры по округу и году",
            "Прогноз риска гибели\n(модель МО)", "Очаги аварийности\nна карте"]
    right = ["Мониторинг DAG,\nперезапуск задач", "Журнал загрузок\nи проверок качества",
             "Выкатка новой версии,\nмиграции схемы", "Резервные копии,\nвосстановление"]
    u = [d.vertex(300, 40 + i * 92, 260, 66, t(s_), uc) for i, s_ in enumerate(left)]
    v = [d.vertex(680, 120 + i * 100, 260, 66, t(s_), uc) for i, s_ in enumerate(right)]
    link = "html=1;endArrow=none;strokeColor=#777777;"
    for i in (0, 1, 2, 3, 4):
        d.edge(an, u[i], "", link)
    for i in (3, 4, 5):
        d.edge(rd, u[i], "", link)
    for x in v:
        d.edge(adm, x, "", link)
    d.save()


ALL = {"source_erd": source_erd, "dwh_layers": dwh_layers, "dag_etl": dag_etl, "infra": infra,
       "bp_asis_tobe": bp_asis_tobe, "use_cases": use_cases, "dwh_erd": dwh_erd}

if __name__ == "__main__":
    for key in sys.argv[1:] or ALL:
        ALL[key]()
