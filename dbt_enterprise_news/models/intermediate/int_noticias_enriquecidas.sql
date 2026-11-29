-- Modelo dbt Intermediate: int_noticias_enriquecidas
SELECT
    fn.news_key,
    fn.source_key,
    ds.feed_id,
    ds.source_domain,
    fn.date_key,
    dd.full_date_iso,
    fn.category_key,
    dc.category_name,
    fn.language_key,
    dl.language_code,
    fn.batch_id,
    fn.title,
    fn.canonical_url,
    fn.published_at_utc,
    fn.collected_at_utc,
    fn.ingestion_lag_seconds
FROM enl_gold.marts_analiticos.fact_news fn
INNER JOIN enl_gold.marts_analiticos.dim_source ds ON fn.source_key = ds.source_key
INNER JOIN enl_gold.marts_analiticos.dim_date dd ON fn.date_key = dd.date_key
INNER JOIN enl_gold.marts_analiticos.dim_category dc ON fn.category_key = dc.category_key
INNER JOIN enl_gold.marts_analiticos.dim_language dl ON fn.language_key = dl.language_key

