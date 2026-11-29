-- Modelo dbt Mart: mart_frescor_ingestao
SELECT
    feed_id,
    MAX(published_at_utc) AS latest_published_at_utc,
    MAX(collected_at_utc) AS latest_collected_at_utc,
    ROUND(AVG(ingestion_lag_seconds), 3) AS avg_ingestion_lag_seconds,
    ROUND(MAX(ingestion_lag_seconds), 3) AS max_ingestion_lag_seconds
FROM int_noticias_enriquecidas
GROUP BY feed_id
ORDER BY feed_id ASC

