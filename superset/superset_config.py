"""Конфигурация Apache Superset для проекта ВКР.

Секреты и параметры подключения берутся из переменных окружения (.env), а не хранятся в коде.
"""
import os

# Ключ подписи сессий и шифрования паролей подключений к БД.
SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]

# Служебная база Superset (пользователи, графики, дашборды) — отдельная БД в том же PostgreSQL.
# Адрес сервера БД задаётся DWH_HOST/DWH_INTERNAL_PORT (в Docker — dwh-postgres:5432).
SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://{os.environ['SUPERSET_DB_USER']}:{os.environ['SUPERSET_DB_PASSWORD']}"
    f"@{os.environ.get('DWH_HOST', 'dwh-postgres')}:{os.environ.get('DWH_INTERNAL_PORT', '5432')}"
    f"/{os.environ['SUPERSET_DB']}"
)

# Интерфейс на русском языке.
BABEL_DEFAULT_LOCALE = "ru"
LANGUAGES = {"ru": {"flag": "ru", "name": "Русский"}, "en": {"flag": "us", "name": "English"}}

# Отключаем загрузку примеров и телеметрию.
SUPERSET_LOAD_EXAMPLES = False
FEATURE_FLAGS = {"DASHBOARD_RBAC": True}

# Русский формат чисел в графиках: пробел — разделитель тысяч, запятая — дробной части.
D3_FORMAT = {"decimal": ",", "thousands": " ", "grouping": [3], "currency": ["", " ₽"]}

# Защита сессий и доступа (модель угроз):
SESSION_COOKIE_HTTPONLY = True             # cookie сессии недоступна из JavaScript
SESSION_COOKIE_SAMESITE = "Lax"            # защита от межсайтовой подделки запросов
SESSION_COOKIE_SECURE = os.environ.get("SUPERSET_HTTPS", "false") == "true"   # в боевой среде за Nginx — true
PERMANENT_SESSION_LIFETIME = 8 * 60 * 60   # сессия — рабочий день
WTF_CSRF_ENABLED = True                    # CSRF-токены для форм и API
PREVENT_UNSAFE_DB_CONNECTIONS = True       # запрет подключений к SQLite и прочим небезопасным источникам
SQLLAB_TIMEOUT = 60                        # тайм-аут запросов SQL Lab, с (совпадает со statement_timeout bi_reader)
AUTH_RATE_LIMITED = True                   # ограничение частоты попыток входа
AUTH_RATE_LIMIT = "5 per second"
