-- Modelo dbt Mart: mart_distribuicao_categorias
SELECT
    category_name,
    COUNT(news_key) AS total_news,
    ROUND(
        (CAST(COUNT(news_key) AS DOUBLE) * 100.0)
        / NULLIF((SELECT COUNT(*) FROM int_noticias_enriquecidas), 0),
        2
    ) AS percentage_share
FROM int_noticias_enriquecidas
GROUP BY category_name
ORDER BY category_name ASC

