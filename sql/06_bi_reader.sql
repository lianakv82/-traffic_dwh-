-- Роль только для чтения витрин: под ней Superset и аналитики обращаются к хранилищу.
-- Пароль задаётся скриптом scripts/init_roles.sh из переменной BI_READER_PASSWORD (.env), не хранится в коде.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'bi_reader') THEN
        CREATE ROLE bi_reader LOGIN;
    END IF;
END $$;
ALTER ROLE bi_reader SET statement_timeout = '60s';           -- защита от «тяжёлых» запросов
ALTER ROLE bi_reader SET default_transaction_read_only = on;
REVOKE ALL ON SCHEMA stg, dwh, meta FROM bi_reader;
GRANT USAGE ON SCHEMA mart TO bi_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO bi_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA mart GRANT SELECT ON TABLES TO bi_reader;
