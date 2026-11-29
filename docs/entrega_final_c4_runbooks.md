# Arquitetura Completa C4 (C1, C2, C3 e Deployment), Dicionário de Dados, ADRs e Runbooks — Etapa 8

## 1. Diagramas C4 Completos (C1, C2, C3 e Deployment)

### 1.1 C3 — Diagrama de Componentes (`src/enterprise_news/`)

```mermaid
flowchart TD
    subgraph PacoteEnterpriseNews["src/enterprise_news/ (Python 3.11 — Sem Any)"]
        GestaoCfg["gestao_configuracao (YAML Loader & Compose Inspector)"]
        NucleoDom["nucleo_dominio (Exceções de Domínio)"]
        IngestaoRss["ingestao_rss (Conditional GET, Rate Limiter, XML Parser)"]
        PersistenciaOp["persistencia_operacional (Locks SQL, ETag, Deduplicação, DLQ)"]
        ExecucaoCelery["execucao_celery (Dispatcher Group, Beat, Backoff + Jitter)"]
        ArmBronze["armazenamento_bronze (S3 Client, Checkpoints, Quarentena, Replay)"]
        TransfMedallion["transformacao_medallion (PySpark Silver/Gold & Great Expectations)"]
        CamadaSql["camada_sql (Catálogos Trino, 10 Modelos dbt, Testes e EXPLAIN)"]
        GovCatalogo["governanca_catalogo (OpenMetadata, Linhagem BFS, 4 Dimensões e LGPD)"]
        ObsAnalytics["observabilidade_analytics (5 Dashboards Superset, Prometheus, Loki, OTel, 5 Alertas)"]
        ValEscala["validacao_escala (Simulador 100 Feeds e Validador E2E)"]
    end

    GestaoCfg --> IngestaoRss
    GestaoCfg --> ExecucaoCelery
    ExecucaoCelery --> IngestaoRss
    ExecucaoCelery --> PersistenciaOp
    IngestaoRss --> ArmBronze
    ArmBronze --> TransfMedallion
    TransfMedallion --> CamadaSql
    CamadaSql --> GovCatalogo
    CamadaSql --> ObsAnalytics
    ValEscala --> ExecucaoCelery
    ValEscala --> TransfMedallion
    ValEscala --> CamadaSql
    ValEscala --> GovCatalogo
    ValEscala --> ObsAnalytics
    NucleoDom -.-> GestaoCfg
    NucleoDom -.-> IngestaoRss
    NucleoDom -.-> ArmBronze
    NucleoDom -.-> TransfMedallion
    NucleoDom -.-> CamadaSql
    NucleoDom -.-> GovCatalogo
    NucleoDom -.-> ObsAnalytics
```

### 1.2 Diagrama de Implantação (Deployment — Rede `news-network` `172.28.50.0/24`)

```mermaid
flowchart LR
    subgraph HostRaiz["Host Linux (Raiz do Projeto / Bind Mounts ./volumes/enl_*)"]
        subgraph ProfileFundacao["Profile: enl_fundacao"]
            Rabbit["enl_rabbitmq (172.28.50.40 | :5673/:15673)"]
            Postgres["enl_postgres (172.28.50.41 | :5433)"]
            Storage["enl_storage (172.28.50.42 | :9010/:9011)"]
        end
        subgraph ProfileIngestao["Profile: enl_ingestao"]
            WorkerRss["enl_celery_worker_rss (172.28.50.43)"]
            BeatRss["enl_celery_beat (172.28.50.44)"]
        end
        subgraph ProfileSqlGov["Profiles: enl_sql & enl_governanca"]
            Trino["enl_trino (172.28.50.45 | :8085)"]
            OpenMeta["enl_openmetadata (172.28.50.46 | :8585)"]
        end
        subgraph ProfileAnalytics["Profile: enl_analytics"]
            Superset["enl_superset (172.28.50.47 | :8088)"]
            Loki["enl_loki (172.28.50.48 | :3100)"]
        end
    end

    BeatRss --> Rabbit
    WorkerRss --> Rabbit
    WorkerRss --> Postgres
    WorkerRss --> Storage
    Trino --> Storage
    OpenMeta --> Postgres
    OpenMeta --> Trino
    Superset --> Postgres
    Superset --> Trino
```

---

## 2. ADRs de Trade-offs Arquiteturais

- **[ADR-001 (Parquet vs. Apache Iceberg)](file:///home/rodrigo/PycharmProjects/datalakehouse_celery/docs/adr/001-formato-parquet-iceberg.md)**: Adoção de Parquet particionado idempotente no Object Storage S3 (`enl-silver` e `enl-gold`), evitando acoplamento a metastore externo pesado e mantendo schemas compatíveis com Trino.
- **ADR-002 (Orquestração Celery + RabbitMQ com Semântica `group` por Feed vs. `chord`)**:
  - *Decisão*: Despachar cada feed RSS elegível como uma tarefa independente em grupo (`enl.rss.coletar_feed_individual` na fila `enl.rss.ingestion`) com lock exclusivo por `feed_id` no PostgreSQL operacional e backoff exponencial com jitter.
  - *Trade-off*: Evita que um único feed lento ou indisponível bloqueie os outros 99 feeds (o que ocorreria em um `chord` síncrono global).
- **ADR-003 (Isolamento por Profiles e Bind Mounts `./volumes/enl_*`)**:
  - *Decisão*: Preservar 100% dos 14 serviços legados do `docker-compose.yaml` e isolar os 9 serviços exclusivos do Enterprise News Lakehouse em profiles (`enl_fundacao`, `enl_ingestao`, `enl_sql`, `enl_governanca`, `enl_analytics`) com diretórios persistentes exclusivamente em `./volumes/enl_*`.

---

## 3. Dicionário de Dados (Data Dictionary — Silver, Dimensões, Fatos e 5 Marts Gold)

| Camada / Tabela | Chave Primária | Colunas Principais | Descrição |
|---|---|---|---|
| `silver_noticias_limpas` | `dedup_hash` | `batch_id`, `feed_id`, `guid`, `title`, `canonical_url`, `summary`, `primary_category`, `language_code`, `published_at_utc`, `collected_at_utc`, `processed_at_utc` | Notícias limpas, URLs HTTPS sem UTM e timestamps UTC |
| `dim_source` | `source_key` | `feed_id`, `source_domain` | Dimensão de fontes RSS G1 |
| `dim_date` | `date_key` | `full_date_iso`, `year`, `month`, `day`, `day_of_week` | Dimensão calendário UTC (`YYYYMMDD`) |
| `dim_category` | `category_key` | `category_name` | Dimensão de editorias/categorias |
| `dim_language` | `language_key` | `language_code` | Dimensão de idioma (`pt-BR`) |
| `fact_news` | `news_key` | `source_key`, `date_key`, `category_key`, `language_key`, `batch_id`, `title`, `canonical_url`, `published_at_utc`, `collected_at_utc`, `ingestion_lag_seconds` | Fato granular de notícias publicadas |
| `fact_feed_execution` | `execution_key` | `source_key`, `date_key`, `batch_id`, `records_read_bronze`, `records_accepted_silver`, `records_Deduplicated`, `records_quarantined`, `executed_at_utc` | Fato operacional de execução por lote |
| `fact_data_quality` | `quality_run_key` | `batch_id`, `date_key`, `total_expectations`, `passed_expectations`, `failed_expectations`, `pass_rate`, `evaluated_at_utc` | Fato de auditoria Great Expectations |
| `mart_volume_diario` | `date_key` | `full_date_iso`, `total_news`, `distinct_sources`, `distinct_categories` | Mart 1 — Dashboard *News Overview* |
| `mart_desempenho_fontes` | `feed_id` | `total_batches`, `total_accepted_news`, `total_quarantined`, `total_deduplicated`, `acceptance_rate` | Mart 2 — Dashboard *RSS Monitoring* |
| `mart_distribuicao_categorias` | `category_name` | `total_news`, `percentage_share` | Mart 3 — Dashboard *News Analytics* |
| `mart_frescor_ingestao` | `feed_id` | `latest_published_at_utc`, `latest_collected_at_utc`, `avg_ingestion_lag_seconds`, `max_ingestion_lag_seconds` | Mart 4 — Dashboard *Lakehouse Operations* |
| `mart_qualidade_dados` | `batch_id` | `pass_rate`, `total_valid_records`, `total_quarantined_records`, `quality_status` | Mart 5 — Dashboard *Data Quality* |

---

## 4. Runbooks Operacionais

### Runbook 1 — Subida Segura dos Serviços Exclusivos (`enl_*`)
1. Copiar `.env.example` para `.env` e definir senhas fortes para `ENL_RABBITMQ_PASSWORD`, `ENL_POSTGRES_PASSWORD`, `ENL_STORAGE_ACCESS_KEY` e `ENL_STORAGE_SECRET_KEY`.
2. Validar sintaxe do Compose:
   ```bash
   docker compose --profile enl_fundacao --profile enl_ingestao --profile enl_sql --profile enl_governanca --profile enl_analytics config
   ```
3. Subir fundação e aguardar healthchecks:
   ```bash
   docker compose --profile enl_fundacao up -d
   ```

### Runbook 2 — Reprocessamento (Replay) de Lote Bronze Parcial ou Falho
1. Identificar lotes no estado `FALHA_PARCIAL` ou `PAYLOAD_GRAVADO` via `RepositorioCheckpointsBronzeSql.listar_lotes_incompletos()`.
2. Acionar `ServicoCamadaBronze.reprocessar_lote_desde_bronze(id_lote)` — o serviço lerá o XML bruto já salvo no bucket `enl-bronze` e gravará apenas os itens faltantes de forma idempotente.

### Runbook 3 — Tratamento de Alertas e Dead Letter Queue (`enl.ops.dlq`)
1. **Alerta `ENL_ALERT_03_FEEDS_FALHOS`**: Consultar `RepositorioOperacionalSql.listar_registros_dlq()` para inspecionar o `motivo_erro` (ex.: `HTTP 502/503` ou mudança de URL no G1).
2. **Alerta `ENL_ALERT_05_QUALIDADE_DEGRADADA`**: Inspecionar os arquivos Parquet em `s3://enl-quarentena/quarentena/silver_rejeitados/` para verificar a coluna `regra_violada` e `motivo_quarentena`.

