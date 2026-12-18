"""Пути проекта и параметры подключения к хранилищу (из переменных окружения / .env)."""
import os
from pathlib import Path

BASE = Path(os.environ.get("PROJECT_DIR", Path(__file__).resolve().parent.parent))
SQL_DIR = BASE / "sql/etl"
RAW_DIR = BASE / "data/raw"                    # исходные файлы справочников (Росстат)
REFERENCE_DIR = BASE / "data/reference"        # собранные справочники
LANDING_DIR = Path(os.environ.get("LANDING_DIR", BASE / "data/landing"))   # слой raw: пакеты источника по датам
SOURCE_DIR = Path(os.environ.get("SOURCE_DIR", BASE.parent / "data_traffic_accidents_126_csv_by_region"))
CALENDAR_URL = os.environ.get("CALENDAR_URL", "https://xmlcalendar.ru/data/ru/{year}/calendar.json")
CALENDAR_YEARS = range(2015, 2028)


def _load_dotenv() -> None:
    """Подхватить .env при локальном запуске (в Docker переменные передаёт compose)."""
    env = BASE / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


def dwh_dsn() -> dict:
    """Параметры подключения psycopg2: в контейнерах хост dwh-postgres:5432, локально 127.0.0.1:DWH_PORT."""
    return {
        "host": os.environ.get("DWH_HOST", "127.0.0.1"),
        "port": int(os.environ.get("DWH_DB_PORT") or os.environ.get("DWH_PORT", 5432)),
        "dbname": os.environ["DWH_DB"],
        "user": os.environ["DWH_USER"],
        "password": os.environ.get("DWH_PASSWORD", ""),
    }
