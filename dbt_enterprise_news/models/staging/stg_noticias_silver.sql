-- Modelo dbt Staging: stg_noticias_silver
SELECT
    dedup_hash,
    batch_id,
    feed_id,
    guid,
    title,
    canonical_url,
    summary,
    primary_category,
    language_code,
    published_at_utc,
    collected_at_utc,
    processed_at_utc
FROM enl_silver.noticias_limpas.silver_noticias_limpas

