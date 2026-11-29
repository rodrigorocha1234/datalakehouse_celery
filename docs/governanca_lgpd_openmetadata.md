# Governança de Dados, OpenMetadata, Linhagem e Conformidade LGPD — Etapa 6

## 1. Catálogo de Dados e Glossário (OpenMetadata)

O serviço `enl_openmetadata` (profile `enl_governanca`, porta `8585`, volume persistente `./volumes/enl_openmetadata` na raiz do projeto) centraliza a governança técnica e de negócio do **Enterprise News Lakehouse**:

- **Domínio**: `jornalismo_analitico`
- **Owner padrão**: `equipe_engenharia_dados`
- **Glossário publicado (`GlossarioEnterpriseNews`)**:
  1. `feed_rss_g1` (*DADO_PUBLICO_EDITORIAL*)
  2. `dedup_hash` (*METADADO_TECNICO*)
  3. `url_canonica` (*DADO_PUBLICO_EDITORIAL*)
  4. `quarentena_medallion` (*METADADO_TECNICO*)
  5. `atraso_ingestao` (*METADADO_TECNICO*)

## 2. Linhagem Ponta a Ponta (Data Lineage)

```mermaid
flowchart LR
    RSS["rss.g1_feeds"]
    PGCtrl["postgres.enl_operacional.enl_controle_feeds"]
    PGBronze["postgres.enl_operacional.enl_bronze_lotes"]
    S3Bronze["s3.enl_bronze.payload_bruto"]
    S3Quar["s3.enl_quarentena.registros_isolados"]
    Silver["trino.enl_silver.noticias_limpas.silver_noticias_limpas"]
    FactNews["trino.enl_gold.marts_analiticos.fact_news (+4 dims / +2 facts)"]
    Marts["trino.enl_gold.marts_analiticos.mart_* (5 Data Marts)"]
    Superset["superset.dashboards_analiticos"]

    RSS --> PGCtrl
    RSS --> S3Bronze
    S3Bronze --> PGBronze
    S3Bronze --> S3Quar
    S3Bronze --> Silver
    Silver --> FactNews
    FactNews --> Marts
    Marts --> Superset
```

## 3. Quatro Dimensões de Qualidade (Great Expectations + OpenMetadata)

1. **Completude (`>= 95%`)**: proporção de registros Silver com `dedup_hash`, `title`, `canonical_url` e `primary_category` preenchidos.
2. **Validade (`>= 90%`)**: proporção de registros aprovados pelas regras de formato HTTPS, tamanho mínimo de título e timestamp UTC frente ao total do lote.
3. **Unicidade (`100%`)**: ausência absoluta de colisões de `dedup_hash` nos datasets Silver e Gold.
4. **Freshness / Frescor (`<= 7200s`)**: latência média entre `published_at_utc` e `collected_at_utc`.

## 4. Conformidade LGPD, Licenciamento RSS, Minimização e Retenção

- **Base Legal e Licenciamento RSS**: O pipeline consome exclusivamente metadados editoriais públicos disponibilizados nos feeds RSS 2.0 oficiais configurados em `config/g1_rss.yaml` (Art. 7º, § 4º da LGPD — dados tornados manifestamente públicos), sem realizar scraping de páginas HTML externas ao RSS.
- **Princípio da Minimização**: Nenhum identificador pessoal sensível ou PII (`cpf`, `rg`, `email_pessoal`, `telefone_pessoal`, `endereco_residencial`) é coletado ou armazenado. O `AvaliadorGovernancaQualidadeLgpd` audita automaticamente os lotes e bloqueia qualquer violação com `ErroConformidadeLgpd`.
- **Política de Retenção por Camada**:
  - **Bronze (`enl-bronze`)**: `365 dias` (para auditoria e replay).
  - **Quarentena (`enl-quarentena`)**: `90 dias` (para diagnóstico e expurgo).
  - **Silver (`enl-silver`)**: `730 dias` (2 anos de histórico limpo).
  - **Gold (`enl-gold`)**: `1825 dias` (5 anos de indicadores agregados e anonimizados).

