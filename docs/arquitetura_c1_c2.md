# Enterprise News Lakehouse — Inventário, Isolamento e Arquitetura C1/C2

> **Etapa 1 — Inspeção e Fundação**  
> Documento de inventário do Docker Compose existente, estratégia de isolamento, arquitetura inicial C4 (Contexto e Containers) e plano de execução.

---

## 1. Inventário do Docker Compose (`docker-compose.yaml`)

O arquivo `docker-compose.yaml` na raiz do projeto declara **23 serviços** na rede `news-network` (`172.28.50.0/24`), divididos entre **14 serviços legados preservados** e **9 serviços exclusivos do Enterprise News Lakehouse (`enl_*`)**, isolados via Docker Compose `profiles`.

### 1.1 Serviços Legados / Existentes (Preservados sem alteração)

| Serviço | Container | Imagem / Build | Profile | Portas Host (127.0.0.1) | IP | Volumes |
|---|---|---|---|---|---|---|
| `rabbitmq` | `news_rabbitmq` | `rabbitmq:4-management` | padrão | `5672`, `15672` | `172.28.50.10` | `./rabbitmq_data` |
| `storage` | `storage` | `rustfs/rustfs:1.0.0-alpha.83` | `servico_ml` | `9000`, `9001` | `172.28.50.28` | `./storage-data` |
| `app` | `rss_app` | `scripts_dockerfile/app_prometheus.Dockerfile` | padrão | `8000` | `172.28.50.20` | `./prometheus_multiproc` |
| `worker_celery_beat` | `worker_celery_beat` | `scripts_dockerfile/celery.Dockerfile` | padrão | — | `172.28.50.21` | `./app`, `./prometheus_multiproc`, `./celerybeat_data` |
| `worker_rss_ingestion` | `worker_rss_ingestion` | `scripts_dockerfile/celery.Dockerfile` | padrão | — | `172.28.50.22` | `./app`, `./prometheus_multiproc` |
| `worker_rss_processar_noticia` | `worker_rss_processar_noticia` | `scripts_dockerfile/celery.Dockerfile` | padrão | — | `172.28.50.23` | `./app`, `./prometheus_multiproc` |
| `worker_monitoramento` | `worker_monitoramento` | `scripts_dockerfile/celery.Dockerfile` | padrão | — | `172.28.50.24` | `./app`, `./prometheus_multiproc` |
| `flower` | `flower` | `mher/flower:latest` | padrão | `5555` | `172.28.50.25` | `./flower_data` |
| `prometheus` | `prometheus` | `prom/prometheus` | padrão | `9090` | `172.28.50.26` | `./vl_prometeus/prometheus.yml`, `./prometheus_data` |
| `grafana` | `grafana` | `grafana/grafana` | padrão | `3000` | `172.28.50.27` | `./grafana_data` |
| `trino` | `trino` | `trinodb/trino:484` | padrão | `8080` | `172.28.50.30` | `./trino_catalog`, `./trino_data` |
| `spark-master` | `spark-master` | `apache/spark:3.5.6` | padrão | `7077`, `8082` | `172.28.50.31` | `./spark_jobs`, `./spark_master_data` |
| `spark-worker` | `spark-worker` | `apache/spark:3.5.6` | padrão | `8083` | `172.28.50.32` | `./spark_jobs`, `./spark_worker_data` |
| `pyspark` | — | `apache/spark:3.5.6` | `spark-tools` | — | `172.28.50.33` | `./spark_jobs`, `./spark_client_data` |

### 1.2 Serviços Exclusivos Enterprise News Lakehouse (`enl_*`)

Todos os serviços `enl_*` utilizam `TZ=America/Sao_Paulo`, healthchecks explícitos e bind mounts exclusivamente sob `./volumes/enl_*` na raiz do projeto.

| Serviço | Imagem / Build | Profile | Portas Host (127.0.0.1) | IP | Volumes (`./volumes/enl_*`) |
|---|---|---|---|---|---|
| `enl_rabbitmq` | `rabbitmq:4-management` | `enl_fundacao` | `5673`, `15673` | `172.28.50.40` | `./volumes/enl_rabbitmq` |
| `enl_postgres` | `postgres:16-alpine` | `enl_fundacao` | `5433` | `172.28.50.41` | `./volumes/enl_postgres` |
| `enl_storage` | `rustfs/rustfs:1.0.0-alpha.83` | `enl_fundacao` | `9010`, `9011` | `172.28.50.42` | `./volumes/enl_storage` |
| `enl_celery_worker_rss` | `scripts_dockerfile/celery.Dockerfile` | `enl_ingestao` | — | `172.28.50.43` | `./volumes/enl_prometheus_multiproc` |
| `enl_celery_beat` | `scripts_dockerfile/celery.Dockerfile` | `enl_ingestao` | — | `172.28.50.44` | `./volumes/enl_celerybeat`, `./volumes/enl_prometheus_multiproc` |
| `enl_trino` | `trinodb/trino:484` | `enl_sql` | `8085` | `172.28.50.45` | `./volumes/enl_trino_catalog`, `./volumes/enl_trino` |
| `enl_openmetadata` | `openmetadata/server:1.5.8` | `enl_governanca` | `8585`, `8586` | `172.28.50.46` | `./volumes/enl_openmetadata` |
| `enl_superset` | `apache/superset:4.0.2` | `enl_analytics` | `8088` | `172.28.50.47` | `./volumes/enl_superset` |
| `enl_loki` | `grafana/loki:3.1.0` | `enl_analytics` | `3100` | `172.28.50.48` | `./volumes/enl_loki` |

---

## 2. Análise de Conflitos e Plano de Isolamento

1. **Portas no Host**: Nenhuma porta de serviço `enl_*` colide com serviços legados (`5673`/`15673` vs `5672`/`15672`; `9010`/`9011` vs `9000`/`9001`; `8085` vs `8080`; `5433`, `8585`, `8586`, `8088`, `3100` dedicadas).
2. **Endereçamento IP**: Legado utiliza `172.28.50.10` e `172.28.50.20..33`; serviços `enl_*` utilizam faixa reservada `172.28.50.40..48` (com `172.28.50.49+` disponível para Spark exclusivo na Etapa 4).
3. **Broker e Filas**: RabbitMQ exclusivo (`enl_rabbitmq`), vhost exclusivo (`enl_vhost`) e prefixo obrigatório `enl.*` para todas as filas (`enl.rss.ingestion`, `enl.medallion.bronze`, `enl.medallion.silver`, `enl.medallion.gold`, `enl.ops.monitoramento`, `enl.ops.dlq`).
4. **Persistência e Storage**: PostgreSQL operacional exclusivo (`enl_postgres`, banco `enl_operacional`), object storage S3 exclusivo (`enl_storage`, buckets `enl-bronze`, `enl-silver`, `enl-gold`, `enl-quarentena`) e volumes persistentes exclusivamente sob `./volumes/enl_*`.
5. **Timezone**: Todos os containers `enl_*` configurados com `TZ=America/Sao_Paulo`; timestamps analíticos persistidos estritamente em `UTC`.

---

## 3. Arquitetura C4 — Nível 1 (Contexto do Sistema)

```mermaid
flowchart LR
    G1["Feeds RSS do G1\n(1 a 100 feeds configuráveis)"] -->|HTTP/XML| ENL["Enterprise News Lakehouse\n(Bronze / Silver / Gold)"]
    Operador["Engenheiro de Dados / SRE"] -->|Configuração YAML & Operação| ENL
    Analista["Analista de Dados / BI"] -->|SQL & Dashboards| ENL
    Governanca["Steward de Dados / LGPD"] -->|Catálogo, Glossário & Lineage| ENL
```

---

## 4. Arquitetura C4 — Nível 2 (Containers)

```mermaid
flowchart TB
    subgraph Ingestao["Orquestração e Ingestão (Etapas 2-3)"]
        Beat["enl_celery_beat\nAgendamento por Feed"]
        RMQ["enl_rabbitmq\nvhost: enl_vhost | filas enl.*"]
        Worker["enl_celery_worker_rss\nColeta RSS + Retries/DLQ"]
        PG["enl_postgres\nCheckpoints & Estado Operacional"]
    end

    subgraph Lakehouse["Armazenamento e Processamento (Etapas 3-5)"]
        S3["enl_storage (RustFS S3)\nenl-bronze / enl-silver / enl-gold / enl-quarentena"]
        Spark["PySpark Medallion\nSilver/Gold + Great Expectations"]
        Trino["enl_trino + dbt Core\nConsultas SQL & Data Marts"]
    end

    subgraph GovernancaBI["Governança e Analytics (Etapas 6-7)"]
        OM["enl_openmetadata\nCatálogo, Glossário & Lineage"]
        Superset["enl_superset\n5 Dashboards Analíticos"]
        Loki["enl_loki + Métricas\nLogs & Alertas"]
    end

    Beat --> RMQ --> Worker
    Worker --> PG
    Worker --> S3
    S3 --> Spark --> S3
    S3 --> Trino
    Trino --> Superset
    Trino --> OM
    PG --> OM
    Worker --> Loki
```

---

## 5. Plano de Execução por Etapas

| Etapa | Escopo Principal | Gate de Aceite |
|---|---|---|
| **1 — Inspeção e Fundação** | Inventário Compose, isolamento `enl_*`, layout `src/enterprise_news/`, YAML validado, volumes `./volumes/enl_*`, C1/C2 | Compose validado, testes de configuração e smoke tests dos serviços `enl_fundacao` |
| **2 — Ingestão RSS/Celery** | Coletor RSS para 1 e N feeds, filas `enl.*`, retries com backoff/jitter, DLQ, rate limit | Testes unitários e de integração com 1 e múltiplos feeds |
| **3 — Bronze e Resiliência** | Persistência bruta em S3 (`enl-bronze`), checkpoint no PostgreSQL, idempotência e replay | Replay idempotente comprovado no object storage |
| **4 — Silver/Gold PySpark** | Transformações Medallion, deduplicação, quarentena e validações Great Expectations | Testes de transformação e qualidade passando |
| **5 — Trino/dbt e SQL** | Catálogos Trino e modelos dbt Core para data marts Gold | Consultas SQL e `dbt test` validados |
| **6 — OpenMetadata e Governança** | Catálogo real, glossário de negócios, lineage e documentação LGPD/retenção | Metadados e lineage verificáveis |
| **7 — Superset e Observabilidade** | 5 dashboards Superset, logs estruturados (Loki) e alertas | Dashboards e telemetria verificáveis |
| **8 — Hardening e Entrega** | Simulação/validação com 100 feeds, C4 completo, ADRs e runbooks | Validação ponta a ponta concluída |
