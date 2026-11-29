-- Modelo dbt Intermediate: int_metricas_fontes
SELECT
    ds.feed_id,
    COUNT(fe.batch_id) AS total_batches,
    SUM(fe.records_read_bronze) AS total_read_bronze,
    SUM(fe.records_accepted_silver) AS total_accepted_news,
    SUM(fe.records_quarantined) AS total_quarantined,
    SUM(fe.records_Deduplicated) AS total_deduplicated
FROM enl_gold.marts_analiticos.fact_feed_execution fe
INNER JOIN enl_gold.marts_analiticos.dim_source ds ON fe.source_key = ds.source_key
GROUP BY ds.feed_id

