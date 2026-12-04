# ADR-001 — Escolha do Formato de Armazenamento Analítico (Parquet vs. Apache Iceberg)

- **Status:** Aceito (Etapa 4 — Medallion Silver/Gold)
- **Data:** 2026-12-03
- **Contexto:** Enterprise News Lakehouse (camadas Silver e Gold sobre object storage S3-compatible `enl_storage`)

## Contexto e Problema

As camadas Silver e Gold do Enterprise News Lakehouse precisam persistir datasets colunares imutáveis e particionados por data (`dt=YYYY-MM-DD`) no object storage exclusivo (`enl-silver` e `enl-gold`), consumidos por PySpark, Trino e dbt Core. É necessário decidir entre adotar **Apache Parquet particionado** imediatamente ou introduzir **Apache Iceberg** desde a Etapa 4.

## Decisão

Adotar **Apache Parquet particionado por data (`dt=YYYY-MM-DD`) e lote (`batch=<id>`)** como formato padrão das camadas Silver e Gold nesta fase, **sem adicionar Apache Iceberg automaticamente**.

## Justificativa

1. **Simplicidade operacional e menor acoplamento**: Parquet nativo funciona diretamente com PySpark 3.5 e Trino sem exigir catálogo externo adicional (Nessie, Hive Metastore ou REST Catalog) nem novos containers no Docker Compose.
2. **Idempotência garantida por design**: como os lotes Bronze/Silver/Gold são gravados com chaves determinísticas (`dt=.../batch=.../part-00000.parquet`) e validação SHA-256 no cliente S3, reprocessamentos e replays são naturalmente seguros.
3. **Evolução controlada**: a arquitetura desacoplada por configuração YAML (`medallion.armazenamento.formato_arquivos`) permite migrar para Iceberg no futuro quando houver necessidade real de *time travel*, *ACID row-level updates/deletes* (ex.: atendimento automatizado de exclusão LGPD em grande escala) ou *schema evolution* concorrente.

## Consequências

- **Positivas:** Menor pegada de memória/CPU local, setup determinístico, compatibilidade direta com PySpark/Trino e zero novos pontos de falha.
- **Negativas / Trade-offs:** Ausência de *time travel* nativo e *MERGE/DELETE* transacional em nível de tabela; mitigado pela política `append_only_idempotente` e reprocessamento por partição/lote a partir da Camada Bronze.
