-- Modelo dbt Mart: mart_volume_diario
SELECT
    date_key,
    full_date_iso,
    COUNT(news_key) AS total_news,
    COUNT(DISTINCT source_key) AS distinct_sources,
    COUNT(DISTINCT category_key) AS distinct_categories
FROM int_noticias_enriquecidas
GROUP BY date_key, full_date_iso
ORDER BY date_key ASC

