-- Modelo dbt Mart: mart_qualidade_dados
SELECT
    fq.batch_id,
    fq.pass_rate,
    fe.records_accepted_silver AS total_valid_records,
    fe.records_quarantined AS total_quarantined_records,
    CASE
        WHEN fq.pass_rate >= 0.90 THEN 'SAUDAVEL'
        ELSE 'ATENCAO'
    END AS quality_status
FROM stg_qualidade_lotes fq
INNER JOIN stg_execucao_feeds fe ON fq.batch_id = fe.batch_id
ORDER BY fq.batch_id ASC

