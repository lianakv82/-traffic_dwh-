"""Все схемы проекта в одном файле draw.io: каждая схема — отдельная страница (вкладка внизу окна draw.io).

Источник: docs/diagrams/drawio/*.drawio (их строит scripts/gen_diagrams.py).
Результат: docs/diagrams/схемы_ВКР.drawio (все схемы) и docs/diagrams/схемы_БД_и_слои.drawio (только модели
данных и слои хранилища, для отдельной отправки). Запуск: python scripts/merge_drawio.py (или make diagrams).
"""
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SRC = BASE / "docs/diagrams/drawio"
OUT = BASE / "docs/diagrams/схемы_ВКР.drawio"

# Название страницы — подпись вкладки.
PAGES = [
    ("bp_asis_tobe", "1 Процесс: как есть и как будет"),
    ("source_erd", "2 Источники данных"),
    ("dwh_layers", "3 Слои хранилища"),
    ("dwh_erd", "4 Созвездие фактов (обзор)"),
    ("dwh_star_accident", "5 Звезда «ДТП»"),
    ("dwh_star_participant", "6 Звезда «Участник»"),
    ("dwh_star_vehicle", "7 Звезда «ТС»"),
    ("dwh_star_accident_full", "8 Звезда «ДТП» (все поля)"),
    ("dwh_star_participant_full", "9 Звезда «Участник» (все поля)"),
    ("dwh_star_vehicle_full", "10 Звезда «ТС» (все поля)"),
    ("dag_etl", "11 DAG загрузки"),
    ("use_cases", "12 Варианты использования"),
    ("infra", "13 Инфраструктура"),
]

# Схемы баз данных и слоёв хранилища: структура источника, слои, модель хранилища со всеми полями.
DB_OUT = BASE / "docs/diagrams/схемы_БД_и_слои.drawio"
DB_PAGES = [
    ("dwh_layers", "1 Слои хранилища"),
    ("source_erd", "2 Источник: структура данных"),
    ("dwh_erd", "3 Хранилище: созвездие фактов"),
    ("dwh_star_accident_full", "4 Факт «ДТП»: звезда и таблицы-мосты"),
    ("dwh_star_participant_full", "5 Факт «Участник»: звезда и таблица-мост"),
    ("dwh_star_vehicle_full", "6 Факт «ТС»: звезда"),
]


def write(pages, out) -> None:
    root = ET.Element("mxfile", host="drawio", type="device")
    for i, (name, title) in enumerate(pages, 1):
        diagram = ET.parse(SRC / f"{name}.drawio").getroot().find("diagram")
        diagram.set("id", f"page{i}")           # id страниц в одном файле должны различаться
        diagram.set("name", title)
        root.append(diagram)
    ET.ElementTree(root).write(out, encoding="utf-8", xml_declaration=False)
    print(f"{len(pages)} страниц -> {out}")


def main() -> None:
    missing = {p.stem for p in SRC.glob("*.drawio")} - {n for n, _ in PAGES}
    if missing:
        raise SystemExit(f"Схемы не включены в общий файл: {sorted(missing)}")
    write(PAGES, OUT)
    write(DB_PAGES, DB_OUT)


if __name__ == "__main__":
    main()
