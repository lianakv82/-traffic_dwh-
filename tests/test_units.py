"""Модульные тесты логики ETL без базы данных."""
from datetime import date, timedelta
from pathlib import Path

import pytest

from etl import extract, references


# ------------------------------------------------------------------ справочник регионов
@pytest.mark.parametrize("dataset, rosstat", [
    ("Кемеровская область", "Кемеровская область - Кузбасс"),
    ("Чувашская Республика", "Чувашская Республика - Чувашия"),
    ("Ханты-Мансийский автономный округ", "Ханты-Мансийский авт. округ - Югра"),
    ("Республика Северная Осетия", "Республика Северная Осетия - Алания"),
    ("Москва", "г. Москва"),
    ("Тюменская область", "Тюменская область без автономных округов"),
])
def test_region_names_match_rosstat(dataset, rosstat):
    assert references.norm(dataset) == references.norm(rosstat)


def test_region_names_differ():
    assert references.norm("Ленинградская область") != references.norm("Ленинград")


# ------------------------------------------------------------------ производственный календарь
def test_calendar_days_marks():
    data = {"year": 2025, "months": [{"month": 1, "days": "1,2,3,4,5,6,7,8,11,12"},
                                     {"month": 4, "days": "5,6,12,13,19,20,26,27,30*"},
                                     {"month": 11, "days": "1*,2,3+,4"}]}
    days = dict(references.calendar_days(data))
    assert days["2025-01-01"] == "Нерабочий"
    assert days["2025-04-30"] == "Предпраздничный"
    assert days["2025-11-01"] == "Предпраздничный"     # рабочая суббота перед праздником
    assert days["2025-11-03"] == "Нерабочий"           # перенесённый выходной «+»
    assert "2025-01-09" not in days                      # рабочий день в список не входит


def test_calendar_cache_has_all_years():
    for year in references.CALENDAR_YEARS:
        assert (references.CALENDAR_DIR / f"ru_{year}.json").exists(), year


# ------------------------------------------------------------------ суточные пакеты источника
def test_entity_of():
    assert extract.entity_of(Path("data_traffic_accidents_126_vehicles_84000000_v20261214.csv")) == "vehicles"
    with pytest.raises(ValueError):
        extract.entity_of(Path("other.csv"))


def _fake_source(tmp_path: Path, sizes: dict[str, int]) -> Path:
    for name, size in sizes.items():
        d = tmp_path / name
        d.mkdir()
        for e in extract.ENTITIES:
            (d / f"data_traffic_accidents_126_{e}_{name[:8]}_v1.csv").write_bytes(b"x" * size)
    return tmp_path


def test_region_groups_cover_all_once(tmp_path):
    sizes = {f"{i:02d}000000_Субъект{i}": (i * 37) % 100 + 1 for i in range(1, 21)}
    groups = extract.region_groups(_fake_source(tmp_path, sizes))
    assert len(groups) == extract.GROUPS
    names = [d.name for g in groups for d in g]
    assert sorted(names) == sorted(sizes)                 # каждый субъект ровно в одной группе
    totals = [sum(sizes[d.name] for d in g) for g in groups]
    assert max(totals) - min(totals) <= max(sizes.values())   # группы близки по объёму


def test_four_days_deliver_whole_dataset(tmp_path):
    (tmp_path / "src").mkdir()
    src = _fake_source(tmp_path / "src", {f"{i:02d}000000_С{i}": i for i in range(1, 9)})
    landing = tmp_path / "landing"
    seen = set()
    for k in range(extract.GROUPS):
        pkg = extract.deliver_package(extract.EPOCH + timedelta(days=k), src, landing)
        seen |= {p.name for p in pkg.iterdir()}
    assert len(seen) == 8
    # пятый день повторяет первый: цикл поставки — четыре дня
    first = {p.name for p in (landing / extract.EPOCH.isoformat()).iterdir()}
    fifth = extract.deliver_package(extract.EPOCH + timedelta(days=4), src, landing)
    assert {p.name for p in fifth.iterdir()} == first


def test_header_check(tmp_path):
    f = tmp_path / "a.csv"
    f.write_text("id,category\n1,Наезд\n", encoding="utf-8")
    with pytest.raises(ValueError):
        extract._check_header(f, ["id", "category", "region"])
    extract._check_header(f, ["id", "category"])


def test_sample_source_headers_match_entities():
    sample = Path(__file__).parent / "data/source"
    for path in sample.rglob("*.csv"):
        extract._check_header(path, extract.ENTITIES[extract.entity_of(path)][1])


# ------------------------------------------------------------------ модель МО
def test_risk_bands():
    np = pytest.importorskip("numpy")
    risk_model = pytest.importorskip("ml.risk_model")
    bands = risk_model.risk_band(np.array([0.01, 0.06, 0.2, 0.5]), base=0.1)
    assert list(bands) == ["Низкий", "Средний", "Высокий", "Очень высокий"]


def test_dataset_has_no_target_leakage():
    from ml.dataset import FEATURES, TARGET
    leaking = {"dead_count", "injured_count", "severity", "health_status", "is_dead", "is_injured", TARGET}
    assert not leaking & set(FEATURES)


def test_epoch_is_date():
    assert isinstance(extract.EPOCH, date)


def test_calendar_unreachable_api_tries_network_once(monkeypatch):
    """API календаря недоступен: прошедшие годы — из кэша без сети, к API — не более одной попытки."""
    from etl import references
    calls = []

    def fail(*args, **kwargs):
        calls.append(args)
        raise OSError("нет сети")

    monkeypatch.setattr(references.urllib.request, "urlopen", fail)
    try_api, years = True, 0
    for year in references.CALENDAR_YEARS:
        data, try_api = references.fetch_calendar(year, try_api)
        assert int(data["year"]) == year
        years += 1
    assert years == len(references.CALENDAR_YEARS)
    assert len(calls) <= 1
