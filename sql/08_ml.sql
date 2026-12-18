-- Результаты модели машинного обучения «риск гибели в ДТП» (ml/risk_model.py, задача ml_risk_model).

-- Метрики каждой версии модели на отложенной выборке (журнал обучения).
CREATE TABLE IF NOT EXISTS mart.ml_model_run (
    run_id        serial PRIMARY KEY,
    trained_at    timestamptz NOT NULL DEFAULT now(),
    model_name    text NOT NULL,
    train_rows    int,
    test_rows     int,
    train_period  text,
    test_period   text,
    roc_auc       numeric(6, 4),
    pr_auc        numeric(6, 4),
    brier         numeric(6, 4),
    f1            numeric(6, 4),
    precision_at  numeric(6, 4),
    recall_at     numeric(6, 4),
    threshold     numeric(6, 4),
    base_rate     numeric(6, 4),
    is_current    boolean NOT NULL DEFAULT true
);

-- Прогноз вероятности гибели для каждого ДТП последнего года (оценка текущей моделью).
CREATE TABLE IF NOT EXISTS mart.ml_accident_risk (
    accident_id     bigint PRIMARY KEY,
    run_id          int REFERENCES mart.ml_model_run,
    year            smallint,
    region_name     text,
    federal_district text,
    accident_type   text,
    latitude        numeric(9, 6),
    longitude       numeric(9, 6),
    risk_score      numeric(6, 4),     -- прогнозная вероятность гибели
    risk_band       text,              -- Низкий / Средний / Высокий / Очень высокий
    is_fatal        boolean            -- факт
);

-- Важность факторов текущей модели (перестановочная) — для доски и интерпретации.
CREATE TABLE IF NOT EXISTS mart.ml_feature_importance (
    run_id      int REFERENCES mart.ml_model_run,
    feature     text,
    importance  numeric(8, 5),
    PRIMARY KEY (run_id, feature)
);

-- Сводка риска по субъектам: прогнозная и фактическая доля ДТП с погибшими.
CREATE OR REPLACE VIEW mart.v_risk_region AS
SELECT year, region_name, federal_district, count(*) AS accidents,
       round(avg(risk_score) * 100, 2)                       AS predicted_fatal_pct,
       round(100.0 * avg(is_fatal::int), 2)                  AS actual_fatal_pct,
       count(*) FILTER (WHERE risk_band IN ('Высокий', 'Очень высокий')) AS high_risk_accidents
FROM mart.ml_accident_risk
GROUP BY 1, 2, 3;

-- Важность признаков текущей модели (таблица ml_feature_importance хранит историю всех запусков) — доска 5.
CREATE OR REPLACE VIEW mart.v_feature_importance AS
SELECT fi.feature, fi.importance
FROM mart.ml_feature_importance fi
JOIN mart.ml_model_run r USING (run_id)
WHERE r.is_current;

GRANT SELECT ON ALL TABLES IN SCHEMA mart TO bi_reader;
