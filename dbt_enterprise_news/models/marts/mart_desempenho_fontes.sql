-- Modelo dbt Mart: mart_desempenho_fontes
SELECT
    feed_id,
    total_batches,
    total_accepted_news,
    total_quarantined,
    total_deduplicated,
    ROUND(CAST(total_accepted_news AS DOUBLE) / NULLIF(total_read_bronze, 0), 4) AS acceptance_rate
FROM int_metricas_fontes
ORDER BY feed_id ASC

