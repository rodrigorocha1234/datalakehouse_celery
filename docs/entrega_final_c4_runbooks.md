# Enterprise News Lakehouse — Entrega Final, Arquitetura C4, Data Dictionary e Runbooks

> **Etapa 8 — Testes, Arquitetura e Entrega**  
> Consolidação arquitetural C4 (C1, C2, C3 e Deployment), ADRs, Data Dictionary, conformidade LGPD, runbooks operacionais, comandos seguros e limitações reais.

---

## 1. Arquitetura C4 Completa

### 1.1 C1 — Diagrama de Contexto
```mermaid
flowchart LR
    G1["Feeds RSS do G1\n(1 a 100 feeds configuráveis)"] -->|HTTPS XML/RSS 2.0| ENL["Enterprise News Lakehouse\n(Bronze / Silver / Gold)"]
    Eng["Engenheiro de Dados / SRE"] -->|YAML, CLI & Runbooks| ENL
    Analista["Analista de BI / Negócios"] -->|Trino SQL & Superset| ENL
    Steward["Steward de Dados / DPO"] -->|OpenMetadata & LGPD| ENL
```

### 1.2 C2 — Diagrama de Containers
```mermaid
flowchart TB
    Beat["enl_celery_beat\nAgendamento por Feed"] --> RMQ["enl_rabbitmq\nvhost: enl_vhost | enl.*"]
    RMQ --> Worker["enl_celery_worker_rss\nColeta, Retries, Lock & DLQ"]
    Worker --> PG["enl_postgres\nCheckpoints, Estado & Deduplicação"]
    Worker --> S3["enl_storage (RustFS S3)\nenl-bronze / enl-silver / enl-gold / enl-quarentena"]
    S3 --> Medallion["Transformadores Medallion\nBronze → Silver → Gold + Qualidade"]
    Medallion --> S3
    S3 --> Trino["enl_trino + dbt Core\n10 Modelos & 5 Data Marts"]
    Trino --> Superset["enl_superset\n5 Dashboards Analíticos"]
    Trino --> OM["enl_openmetadata\nCatálogo, Glossário & Lineage"]
    Worker --> Loki["enl_loki + Prometheus\nLogs Sanitizados, Métricas & Alertas"]
```

### 1.3 C3 — Diagrama de Componentes (`src/enterprise_news/`)
```mermaid
flowchart LR
    CFG["gestao_configuracao\nYAML + Inspetor Compose"] --> RSS["ingestao_rss\nHTTP, Rate Limit, XML, Coletor"]
    CFG --> CEL["execucao_celery\nOrquestrador, Retries, Beat, App"]
    RSS --> CEL
    CEL --> PG["persistencia_operacional\nMemória, SQLite & Postgres DB-API"]
    CEL --> BRZ["armazenamento_bronze\nCliente S3, Checkpoints, Replay"]
    BRZ --> MED["transformacao_medallion\nSilver, Gold, Schemas, Qualidade"]
    MED --> SQL["camada_sql\nCatálogos Trino & Executor dbt"]
    SQL --> GOV["governanca_catalogo\nOpenMetadata, Lineage & LGPD"]
    SQL --> OBS["observabilidade_analytics\nSuperset, Telemetria & 5 Alertas"]
    OBS --> VAL["validacao_escala\nSimulador 100 Feeds & Validador E2E"]
```

### 1.4 Deployment — Isolamento Docker Compose e Volumes
- **Rede**: `news-network` (`172.28.50.0/24`), faixa reservada `172.28.50.40..48` para serviços exclusivos `enl_*` (preservando os 14 serviços legados em `172.28.50.10` e `172.28.50.20..33`).
- **Timezone**: `TZ=America/Sao_Paulo` em todos os containers `enl_*`; timestamps analíticos persistidos em `UTC`.
- **Volumes persistentes obrigatórios (todos na raiz do projeto em `./volumes/enl_*`)**:
  - `./volumes/enl_rabbitmq`, `./volumes/enl_postgres`, `./volumes/enl_storage`
  - `./volumes/enl_celerybeat`, `./volumes/enl_prometheus_multiproc`
  - `./volumes/enl_trino`, `./volumes/enl_trino_catalog`
  - `./volumes/enl_spark_master`, `./volumes/enl_spark_worker`, `./volumes/enl_spark_client`, `./volumes/enl_spark_jobs`
  - `./volumes/enl_openmetadata`, `./volumes/enl_superset`, `./volumes/enl_loki`

---

## 2. Resumo de ADRs e Trade-offs

| ADR | Decisão | Trade-off Principal |
|---|---|---|
| **ADR-001** ([001-formato-parquet-iceberg.md](file:///home/rodrigo/PycharmProjects/datalakehouse_celery/docs/adr/001-formato-parquet-iceberg.md)) | **Parquet particionado** (`dt=YYYY-MM-DD/batch=...`) no S3 sem Iceberg automático | Menor pegada operacional e compatibilidade direta com PySpark/Trino; sem *time travel* nativo, mitigado por replay idempotente desde Bronze |
| **ADR-002 (Isolamento)** | Serviços exclusivos `enl_*` via Docker Compose `profiles` e filas `enl.*` | Preserva 100% dos serviços legados sem colisão de portas/IPs/dados |
| **ADR-003 (Semântica de Entrega)** | *At-least-once* com `acks_late=True`, lock por feed e escrita idempotente SHA-256 | Evita perda silenciosa em reinícios de worker ao custo de deduplicação explícita |

---

## 3. Data Dictionary (Bronze / Silver / Gold)

| Camada | Dataset / Tabela | Chave Primária / Natural | Retenção | Descrição |
|---|---|---|---|---|
| **Bronze** | `s3://enl-bronze/bronze/g1_rss/.../payload.xml` | `(feed_id, batch_id, sha256)` | 365 dias | Payload RSS bruto original + metadados HTTP/UTC |
| **Quarentena** | `s3://enl-quarentena/quarentena/...` | `(batch_id, dedup_hash)` | 90 dias | Payloads XML inválidos e registros rejeitados na Silver |
| **Silver** | `enl_silver.noticias_limpas.silver_noticias_limpas` | `dedup_hash` | 730 dias | Notícias limpas, URL canônica HTTPS, timestamps UTC |
| **Gold (Dims)** | `dim_source`, `dim_date`, `dim_category`, `dim_language` | `*_key` | 1825 dias | Dimensões conformadas do modelo estrela |
| **Gold (Fatos)** | `fact_news`, `fact_feed_execution`, `fact_data_quality` | `news_key` / `batch_id` | 1825 dias | Fatos de notícias, execuções de lote e qualidade |
| **Gold (Marts)** | `mart_volume_diario`, `mart_desempenho_fontes`, `mart_distribuicao_categorias`, `mart_frescor_ingestao`, `mart_qualidade_dados` | `date_key` / `feed_id` / `category_name` / `batch_id` | 1825 dias | 5 Data Marts servidos pelo Trino aos 5 dashboards Superset |

---

## 4. Variáveis de Ambiente e Comandos Seguros

Todas as credenciais permanecem fora do Git (`.env` ignorado; modelo em [.env.example](file:///home/rodrigo/PycharmProjects/datalakehouse_celery/.env.example)):
- `ENL_RABBITMQ_*`, `ENL_POSTGRES_*`, `ENL_STORAGE_*`, `ENL_TRINO_PORT`, `ENL_OPENMETADATA_*`, `ENL_SUPERSET_*`, `ENL_LOKI_PORT`, `TZ=America/Sao_Paulo`.

### Comandos Seguros de Operação e Validação
```bash
# Validar sintaxe do Docker Compose (todos os perfis)
docker compose --profile '*' config --quiet

# Subir apenas fundação isolada sem afetar serviços legados
docker compose --profile enl_fundacao up -d

# CLI oficial do Lakehouse
PYTHONPATH=src .venv/bin/python -m enterprise_news inspecionar-fundacao
PYTHONPATH=src .venv/bin/python -m enterprise_news simular-escala --feeds 100
PYTHONPATH=src .venv/bin/python -m enterprise_news validar-e2e

# Qualidade de código e suíte completa de testes
.venv/bin/ruff check src/ tests/
.venv/bin/python -m pytest -v
```

---

## 5. Runbooks Operacionais

1. **Feed em DLQ (`enl.ops.dlq`)**:
   - Inspecionar motivo em `enl_registros_dlq` (HTTP 503, timeout, XML inválido).
   - Validar disponibilidade da URL HTTPS do feed; corrigir configuração em `config/g1_rss.yaml` se necessário e reexecutar tarefa individual.
2. **Falha Parcial / Worker Reiniciado na Camada Bronze**:
   - Consultar `RepositorioCheckpointsBronzeSql.listar_lotes_incompletos()`.
   - Executar `ServicoCamadaBronze.reprocessar_lote_desde_bronze(id_lote)` — itens já gravados são ignorados por idempotência SHA-256.
3. **Schema Drift Detectado (`ErroDerivaSchema`)**:
   - Verificar campos ausentes ou inesperados no payload Bronze em `enl-bronze`.
   - Atualizar contrato em `config/camadas_medallion.yaml` e reprocessar o lote desde Bronze.
4. **Qualidade Degradada ou Alerta Disparado**:
   - Consultar `mart_qualidade_dados` e `s3://enl-quarentena/quarentena/silver_rejeitados/`.
   - Corrigir causa raiz (fonte RSS ou regra Silver) e revalidar via `AvaliadorGovernancaQualidadeLgpd`.
5. **Suspeita de Exposição PII / LGPD**:
   - `AvaliadorGovernancaQualidadeLgpd` e `GerenciadorDashboardsSuperset` bloqueiam automaticamente campos PII (`cpf`, `rg`, `email_pessoal`, etc.). Caso acionado, expurgar objeto em quarentena e revisar mapeamento de campos.

---

## 6. Limitações Reais Conhecidas
- A validação de escala com 100 feeds e a validação E2E utilizam fixtures RSS controladas e adaptadores em memória/SQLite para execução determinística em CI sem depender de internet externa ou subida simultânea de todos os containers pesados (OpenMetadata/Superset).
- O ambiente virtual `.venv` local possui `pytest`, `ruff`, `PyYAML`, `requests` e `prometheus_client`; a execução distribuída live contra containers `enl_*` requer instalação das dependências opcionais (`celery`, `boto3`, `psycopg`, `mypy`) e ativação dos respectivos `profiles` no Docker Compose.
