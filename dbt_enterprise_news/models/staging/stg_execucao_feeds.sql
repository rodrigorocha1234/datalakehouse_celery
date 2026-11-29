-- Modelo dbt Staging: stg_execucao_feeds
SELECT
    execution_key,
    source_key,
    date_key,
    batch_id,
    records_read_bronze,
    records_accepted_silver,
    records_Deduplicated,
    records_quarantined,
    executed_at_utc
FROM enl_gold.marts_analiticos.fact_feed_execution

