-- Доска «Риск гибели в ДТП» показывала важность признаков, просуммированную по всем запускам модели.
-- Представление отдаёт важность только текущей модели; Superset читает его под ролью bi_reader.
CREATE OR REPLACE VIEW mart.v_feature_importance AS
SELECT fi.feature, fi.importance
FROM mart.ml_feature_importance fi
JOIN mart.ml_model_run r USING (run_id)
WHERE r.is_current;

GRANT SELECT ON mart.v_feature_importance TO bi_reader;
