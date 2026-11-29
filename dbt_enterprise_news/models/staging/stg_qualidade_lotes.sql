-- Modelo dbt Staging: stg_qualidade_lotes
SELECT
    quality_run_key,
    batch_id,
    date_key,
    total_expectations,
    passed_expectations,
    failed_expectations,
    pass_rate,
    evaluated_at_utc
FROM enl_gold.marts_analiticos.fact_data_quality

