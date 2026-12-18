"""Внешние источники хранилища (кроме основного набора ДТП):

1) Росстат: «Численность населения по полу по субъектам РФ на 1 января 2022–2024 гг.» (XLS,
   https://rosstat.gov.ru/folder/12781) — для показателей на 100 тыс. жителей и федеральных округов;
2) производственный календарь РФ (HTTP API xmlcalendar.ru, JSON) — нерабочие и предпраздничные дни
   для измерения dim_date.

Субъекты набора ДТП заданы кодом ОКТМО и наименованием в имени папки («45000000_Москва»); соответствие
наименованиям Росстата устанавливается нормализацией названий. Ответы календаря кэшируются в
data/raw/calendar/, поэтому при недоступности API загрузка использует последнюю полученную версию.
"""
import json
import logging
import re
import urllib.request
from datetime import date
from pathlib import Path

import pandas as pd

from etl.db import cursor, logged_step
from etl.settings import CALENDAR_URL, CALENDAR_YEARS, RAW_DIR, REFERENCE_DIR, SOURCE_DIR

log = logging.getLogger("etl")

ROSSTAT_FILE = RAW_DIR / "rosstat_population_2022_2024.xls"
REGIONS_FILE = REFERENCE_DIR / "regions.csv"
CALENDAR_DIR = RAW_DIR / "calendar"
YEARS = ["2022", "2023", "2024"]

# Субъекты без кода ОКТМО в наборе: федеральная территория «Сириус» (с 2021 г.).
EXTRA = {"Сириус": ("00000001", "Федеральная территория «Сириус»", "Южный федеральный округ")}


def norm(name: str) -> str:
    """Нормализация названия субъекта для сопоставления набора ДТП и таблицы Росстата."""
    s = name.lower().replace("ё", "е").replace("—", "-").replace("–", "-")
    s = re.sub(r"^г\.\s*", "", s)
    s = re.sub(r"\(?без автономн\w* округ\w*\)?|без автономи\w*", "", s)
    s = s.replace("авт. округ", "автономный округ")
    s = re.sub(r"\s*-\s*(кузбасс|чувашия|алания|югра)$", "", s)
    s = re.sub(r"\s*-\s*", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def read_rosstat(year: str) -> pd.DataFrame:
    """Лист Росстата за год → субъект, федеральный округ, всё / городское / сельское население."""
    raw = pd.read_excel(ROSSTAT_FILE, sheet_name=year, header=None)
    rows, district = [], None
    for _, line in raw.iterrows():
        name, population = line[0], line[1]
        if not isinstance(name, str) or not isinstance(population, (int, float)) or pd.isna(population):
            continue
        name = name.strip()
        if name == "Российская Федерация":
            continue
        if name.endswith("федеральный округ"):
            district = name
            continue

        def num(v):
            return 0 if isinstance(v, str) and v.strip() in ("–", "-") else int(v)
        rows.append({"rosstat_name": name, "federal_district": district, f"pop_{year}": num(line[1]),
                     f"urban_{year}": num(line[4]), f"rural_{year}": num(line[7])})
    return pd.DataFrame(rows)


def dataset_regions(source_dir: Path = SOURCE_DIR) -> pd.DataFrame:
    rows = []
    for d in sorted(p for p in source_dir.iterdir() if p.is_dir()):
        code, _, name = d.name.partition("_")
        if not name:                                     # папка без кода («Сириус»)
            code, name, fd = EXTRA[d.name]
            rows.append({"oktmo_code": code, "region_name": name, "federal_district": fd})
        else:
            # короткое название для досок: «Тюменская область (без автономных округов)» → «Тюменская область»
            rows.append({"oktmo_code": code, "region_name": re.sub(r"\s*\(без автоном[^)]*\)", "", name),
                         "federal_district": None})
    # столбец округа есть всегда (заполнен только у субъектов без кода), иначе слияние с Росстатом не даст суффикса
    return pd.DataFrame(rows, columns=["oktmo_code", "region_name", "federal_district"])


def build_region_reference() -> pd.DataFrame:
    ros = read_rosstat(YEARS[0])
    for y in YEARS[1:]:
        ros = ros.merge(read_rosstat(y).drop(columns="federal_district"), on="rosstat_name")
    # Для Архангельской и Тюменской областей берётся население без автономных округов (они — отдельные субъекты).
    ros = ros[~ros["rosstat_name"].isin(["Архангельская область", "Тюменская область"])]
    ros["key"] = ros["rosstat_name"].map(norm)
    regions = dataset_regions()
    regions["key"] = regions["region_name"].map(norm)
    out = regions.merge(ros, on="key", how="left", suffixes=("", "_ros"), validate="one_to_one")
    out["federal_district"] = out["federal_district"].fillna(out["federal_district_ros"])
    missing = out[out["federal_district"].isna()]
    if not missing.empty:
        raise ValueError(f"Субъекты не сопоставлены с Росстатом: {missing['region_name'].tolist()}")
    cols = ["oktmo_code", "region_name", "federal_district", "pop_2022", "pop_2023", "pop_2024",
            "urban_2024", "rural_2024"]
    for c in cols[3:]:
        out[c] = out[c].astype("Int64")
    return out[cols].sort_values("oktmo_code").reset_index(drop=True)


def fetch_calendar(year: int, try_api: bool = True) -> tuple[dict, bool]:
    """Производственный календарь за год и признак, стоит ли обращаться к API за следующими годами.

    Календарь прошедших лет не меняется, поэтому при наличии кэша data/raw/calendar/ он берётся из кэша без
    обращения к сети; из API запрашиваются текущий и следующий годы. Если API недоступен, используется кэш,
    а остальные годы читаются из кэша без новых попыток (чтобы не ждать тайм-аут по каждому году).
    """
    cache = CALENDAR_DIR / f"ru_{year}.json"
    if cache.exists() and year < date.today().year:
        return json.loads(cache.read_text(encoding="utf-8")), try_api
    if try_api:
        try:
            with urllib.request.urlopen(CALENDAR_URL.format(year=year), timeout=10) as resp:
                data = json.load(resp)
            CALENDAR_DIR.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            return data, True
        except Exception as exc:                        # noqa: BLE001 — источник внешний, работаем из кэша
            if not cache.exists():
                raise
            log.warning("Календарь %s: API недоступен (%s), используется кэш", year, exc)
            try_api = False
    if not cache.exists():
        raise FileNotFoundError(f"Нет календаря за {year}: API недоступен, кэша {cache} нет")
    return json.loads(cache.read_text(encoding="utf-8")), try_api


def calendar_days(data: dict) -> list[tuple[str, str]]:
    """Разбор формата xmlcalendar: days = '1,2,3*,8+' — нерабочие дни месяца;
    «*» — предпраздничный (сокращённый) рабочий день, «+» — перенесённый выходной."""
    year = int(data["year"])
    out = []
    for m in data["months"]:
        for token in str(m["days"]).split(","):
            token = token.strip()
            if not token:
                continue
            day = int(re.sub(r"\D", "", token))
            kind = "Предпраздничный" if token.endswith("*") else "Нерабочий"
            out.append((f"{year}-{int(m['month']):02d}-{day:02d}", kind))
    return out


def build_references(**_) -> None:
    """Задача DAG: собрать справочник регионов (CSV) из XLS Росстата и папок набора."""
    with logged_step("references:build", "rosstat") as counters:
        regions = build_region_reference()
        REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
        regions.to_csv(REGIONS_FILE, index=False, encoding="utf-8")
        counters["rows_out"] = len(regions)


def load_references(**_) -> None:
    """Задача DAG: загрузить справочник регионов и производственный календарь в stg."""
    with logged_step("references:load", "rosstat+xmlcalendar") as counters:
        regions = pd.read_csv(REGIONS_FILE, dtype={"oktmo_code": str})
        days, try_api = [], True
        for year in CALENDAR_YEARS:
            data, try_api = fetch_calendar(year, try_api)
            days += calendar_days(data)
        with cursor() as cur:
            cur.execute("TRUNCATE stg.region_ref, stg.calendar_day")
            for r in regions.itertuples(index=False):
                cur.execute(
                    "INSERT INTO stg.region_ref VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    [None if pd.isna(v) else (int(v) if isinstance(v, float) else v) for v in r])
            cur.executemany("INSERT INTO stg.calendar_day (day_date, day_type) VALUES (%s, %s) "
                            "ON CONFLICT DO NOTHING", days)
        counters["rows_out"] = len(regions) + len(days)
