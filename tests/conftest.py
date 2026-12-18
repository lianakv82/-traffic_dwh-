"""Общие настройки тестов: источник — выборка tests/data/source (один субъект, 300 ДТП разных лет),
слой raw — временный каталог. Переменные задаются до импорта пакета etl (пути читаются при импорте)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SOURCE_DIR", str(ROOT / "tests/data/source"))
os.environ.setdefault("LANDING_DIR", tempfile.mkdtemp(prefix="traffic_landing_"))
os.environ.setdefault("EMULATE_SOURCE", "1")
# Внешний API календаря в тестах не вызывается: недоступный адрес → чтение кэша data/raw/calendar/.
os.environ.setdefault("CALENDAR_URL", "http://127.0.0.1:9/{year}.json")
