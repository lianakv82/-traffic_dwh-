"""Извлечение: приём суточного пакета источника (слой raw) и загрузка файлов в промежуточный слой stg.

Источник — набор «ДТП в России» (tochno.st): CSV в UTF-8 с разбивкой по субъектам РФ, три файла на субъект
(accidents, participants, vehicles). По условию задания каждые сутки из системы-источника поступает объём,
равный четверти набора. Это моделируется так: субъекты разбиты на 4 группы равного объёма, в день D поступает
группа (D mod 4) — пакет data/landing/<ГГГГ-ММ-ДД>/<ОКТМО>_<субъект>/*.csv. Пакет кладёт «источник»
(на стенде его формирует эмулятор deliver_package при EMULATE_SOURCE=1), ETL его только читает.

Загрузка в stg — командой COPY потоком из файла (без чтения в память), поля — текст. Файл, уже загруженный
ранее с той же контрольной суммой MD5, повторно не загружается: набор обновляется раз в месяц, и неизменённые
файлы в суточном пакете пропускаются, что сокращает время загрузки.
"""
import csv
import hashlib
import logging
import os
import shutil
from datetime import date
from pathlib import Path

from etl.db import connect, cursor, logged_step, query_one
from etl.settings import LANDING_DIR, SOURCE_DIR

log = logging.getLogger("etl")

ENTITIES = {
    "accidents": ("stg.accident", ["id", "tags", "category", "region", "county", "address", "longitude", "latitude",
                                   "nearby", "datetime", "light", "weather", "road_conditions", "participants_count",
                                   "participant_categories", "severity", "dead_count", "injured_count", "oktmo",
                                   "level", "empt_number", "removed_from_source"]),
    "participants": ("stg.participant", ["accident_id", "vehicle_id", "participant_id", "role", "gender",
                                         "violations", "health_status", "years_of_driving_experience"]),
    "vehicles": ("stg.vehicle", ["accident_id", "vehicle_id", "category", "brand", "model", "color", "year"]),
}
GROUPS = 4                      # четверть набора в сутки
EPOCH = date(2026, 12, 1)       # начало цикла поставки


def entity_of(path: Path) -> str:
    for entity in ENTITIES:
        if f"_126_{entity}_" in path.name:
            return entity
    raise ValueError(f"Неизвестный тип файла: {path.name}")


# ------------------------------------------------------------------ источник (эмуляция поставки)
def region_groups(source_dir: Path = SOURCE_DIR) -> list[list[Path]]:
    """Разбить папки субъектов на GROUPS групп примерно равного объёма (жадно, от крупных к мелким)."""
    dirs = [d for d in source_dir.iterdir() if d.is_dir() and any(d.glob("*.csv"))]
    sizes = {d: sum(f.stat().st_size for f in d.glob("*.csv")) for d in dirs}
    groups: list[list[Path]] = [[] for _ in range(GROUPS)]
    totals = [0] * GROUPS
    for d in sorted(dirs, key=lambda x: (-sizes[x], x.name)):
        i = totals.index(min(totals))
        groups[i].append(d)
        totals[i] += sizes[d]
    return [sorted(g) for g in groups]


def deliver_package(package_date: date, source_dir: Path = SOURCE_DIR, landing_dir: Path = LANDING_DIR) -> Path:
    """Сформировать суточный пакет источника: группа субъектов (номер дня mod 4) → landing/<дата>/.
    Файлы связываются жёсткими ссылками (без копирования), при невозможности — копируются."""
    group = region_groups(source_dir)[(package_date - EPOCH).days % GROUPS]
    target = landing_dir / package_date.isoformat()
    for d in group:
        (target / d.name).mkdir(parents=True, exist_ok=True)
        for f in d.glob("*.csv"):
            dst = target / d.name / f.name
            if not dst.exists():
                try:
                    os.link(f, dst)
                except OSError:
                    shutil.copy2(f, dst)
    log.info("Пакет %s: %d субъектов", target, len(group))
    return target


# ------------------------------------------------------------------ приём пакета
def receive_package(ds: str | None = None, **_) -> int:
    """Задача DAG: зарегистрировать пакет дня ds в meta.batch (при отсутствии — сформировать эмулятором)."""
    package_date = date.fromisoformat(ds) if ds else date.today()
    package_dir = LANDING_DIR / package_date.isoformat()
    if not package_dir.exists() and os.environ.get("EMULATE_SOURCE", "1") == "1":
        deliver_package(package_date)
    if not package_dir.exists():
        raise FileNotFoundError(f"Пакет источника не поступил: {package_dir}")
    files = sorted(package_dir.rglob("*.csv"))
    with cursor() as cur:
        # незавершённые пакеты прошлых запусков закрываются как failed
        cur.execute("UPDATE meta.batch SET status = 'failed', finished_at = now() WHERE status = 'running'")
        cur.execute(
            "INSERT INTO meta.batch (package_date, package_dir, files, bytes) VALUES (%s, %s, %s, %s) "
            "RETURNING batch_id",
            (package_date, str(package_dir), len(files), sum(f.stat().st_size for f in files)),
        )
        batch_id = cur.fetchone()[0]
    log.info("Пакет %s принят: batch_id=%s, файлов %d", package_date, batch_id, len(files))
    return batch_id


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_header(path: Path, expected: list[str]) -> None:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        header = next(csv.reader(fh))
    if header != expected:
        raise ValueError(f"{path.name}: состав полей изменился в источнике: {header}")


def load_stg(force: bool = False, **_) -> None:
    """Задача DAG: очистить stg и загрузить в него новые и изменённые файлы текущего пакета."""
    with logged_step("extract:load_stg", "landing") as counters:
        batch_id, package_dir = query_one(
            "SELECT batch_id, package_dir FROM meta.batch WHERE status = 'running' ORDER BY batch_id DESC LIMIT 1")
        files = sorted(Path(package_dir).rglob("*.csv"))
        conn = connect()
        loaded = skipped = rows = 0
        try:
            with conn, conn.cursor() as cur:
                cur.execute("TRUNCATE stg.accident, stg.participant, stg.vehicle")
            # Субъект пропускается, только если не изменился ни один из трёх его файлов: факты участников и ТС
            # строятся по записям ДТП того же пакета.
            by_region: dict[Path, list[tuple[Path, str]]] = {}
            for path in files:
                by_region.setdefault(path.parent, []).append((path, _md5(path)))
            to_load = []
            for region_files in by_region.values():
                with conn, conn.cursor() as cur:
                    unchanged = 0
                    for path, md5 in region_files:
                        cur.execute(
                            "SELECT 1 FROM meta.source_file f JOIN meta.batch b USING (batch_id) "
                            "WHERE f.file_name = %s AND f.md5 = %s AND b.status = 'success' LIMIT 1",
                            (path.name, md5))
                        unchanged += cur.fetchone() is not None
                if unchanged == len(region_files) and not force:
                    skipped += len(region_files)
                else:
                    to_load += region_files
            for path, md5 in to_load:
                table, columns = ENTITIES[entity_of(path)]
                entity = entity_of(path)
                with conn, conn.cursor() as cur:
                    _check_header(path, columns)
                    cur.execute("SELECT set_config('etl.batch_id', %s, true), set_config('etl.src_file', %s, true)",
                                (str(batch_id), path.name))
                    with path.open("rb") as fh:
                        cur.copy_expert(
                            f"COPY {table} ({', '.join(columns)}) FROM STDIN "
                            "WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')", fh)
                    n = cur.rowcount
                    cur.execute(
                        "INSERT INTO meta.source_file (batch_id, file_name, entity, oktmo, bytes, md5, rows_loaded) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (batch_id, path.name, entity, path.parent.name.split("_")[0], path.stat().st_size, md5, n))
                rows += n
                loaded += 1
                log.info("%s → %s: %d строк", path.name, table, n)
        finally:
            conn.close()
        log.info("Загружено файлов %d, пропущено без изменений %d", loaded, skipped)
        counters["rows_in"] = len(files)
        counters["rows_out"] = rows
