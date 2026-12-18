"""Скриншоты досок Superset (проверка отрисовки досок).

Требуется playwright + chromium: pip install playwright && python -m playwright install chromium
Запуск: OUT=docs/dashboards python superset/screenshot_dashboards.py [slug …]
Для каждой доски выводит найденные на странице ошибки графиков (пустой список — всё отрисовалось).
"""
import asyncio
import os
import sys
from pathlib import Path

from playwright.async_api import async_playwright

BASE = Path(__file__).resolve().parent.parent
URL = os.environ.get("SUPERSET_URL", "http://127.0.0.1:8089")
SLUGS = sys.argv[1:] or ["traffic-1-overview", "traffic-2-conditions", "traffic-3-participants", "traffic-4-hotspots",
                         "traffic-5-risk"]
ERROR_SELECTOR = ".alert-danger, [data-test=error-message], .ant-alert-error"


def load_env() -> dict:
    env = {}
    for line in (BASE / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip()
    return env


async def main(out_dir: Path) -> None:
    env = load_env()
    out_dir.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        # Подложка карты (тайлы OpenStreetMap) загружается через прокси окружения, если он задан.
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        browser = await p.chromium.launch(
            proxy={"server": proxy, "bypass": "127.0.0.1,localhost"} if proxy else None)
        page = await browser.new_page(viewport={"width": 1600, "height": 1000}, locale="ru-RU")
        await page.goto(f"{URL}/login/")
        await page.fill("input[name=username], #username", env["SUPERSET_ADMIN_USER"])
        await page.fill("input[name=password], #password", env["SUPERSET_ADMIN_PASSWORD"])
        await page.keyboard.press("Enter")
        await page.wait_for_timeout(3000)
        for slug in SLUGS:
            await page.goto(f"{URL}/superset/dashboard/{slug}/?standalone=1")
            await page.wait_for_timeout(15000)               # графики загружаются асинхронно
            errors = await page.locator(ERROR_SELECTOR).all_inner_texts()
            await page.screenshot(path=str(out_dir / f"{slug}.png"), full_page=True)
            print(slug, "errors:", [e[:200] for e in errors])
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main(Path(os.environ.get("OUT", BASE / "docs/dashboards"))))
