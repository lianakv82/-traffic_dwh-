"""Создать .env из .env.example: каждое значение change_me заменяется случайным паролем или ключом.

Существующий .env не перезаписывается. Права файла — 600 (читает только владелец).
AIRFLOW_FERNET_KEY получает ключ в формате Fernet (32 случайных байта в base64), AIRFLOW_UID — UID текущего
пользователя. Нужен только Python 3 из стандартной поставки. Запуск: make env (или python3 scripts/make_env.py).
"""
import base64
import os
import secrets
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
EXAMPLE, ENV = BASE / ".env.example", BASE / ".env"


def value(key: str) -> str:
    if key == "AIRFLOW_FERNET_KEY":
        return base64.urlsafe_b64encode(os.urandom(32)).decode()
    if key.endswith("SECRET_KEY"):
        return secrets.token_urlsafe(48)
    return secrets.token_urlsafe(18)      # пароль: 24 символа из букв, цифр, «-» и «_»


def main() -> None:
    if ENV.exists():
        sys.exit(".env уже существует: удалите его вручную, если нужно создать заново")
    lines = []
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        key, sep, val = line.partition("=")
        if sep and not line.lstrip().startswith("#"):
            if val.strip() == "change_me":
                line = f"{key}={value(key.strip())}"
            elif key.strip() == "AIRFLOW_UID" and hasattr(os, "getuid"):
                line = f"{key}={os.getuid()}"
        lines.append(line)
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ENV.chmod(0o600)
    print(f"Создан {ENV} (права 600). Проверьте SOURCE_DIR и порты; пароли входа — SUPERSET_ADMIN_PASSWORD и "
          "AIRFLOW_ADMIN_PASSWORD.")


if __name__ == "__main__":
    main()
