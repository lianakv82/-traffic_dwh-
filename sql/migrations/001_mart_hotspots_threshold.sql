-- Пример миграции (шаблон для изменений после выпуска): индекс для отбора очагов аварийности по субъекту.
-- Миграции применяет scripts/migrate.py; применённые версии и контрольные суммы — meta.schema_migrations.
CREATE INDEX IF NOT EXISTS mv_hotspots_region_idx ON mart.mv_hotspots (region_name);
