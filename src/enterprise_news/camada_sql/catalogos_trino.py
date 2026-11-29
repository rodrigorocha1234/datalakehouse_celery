"""Inspeção e geração de DDL para catálogos Trino apontando para Parquet no Object Storage S3."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import final

from enterprise_news.gestao_configuracao.configuracao_sql import ConfiguracaoCamadaSql
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroCatalogoTrino


@final
@dataclass(frozen=True)
class EspecificacaoCatalogoTrino:
    """Metadados validados de um arquivo .properties de catálogo Trino."""

    nome_catalogo: str
    conector: str
    endpoint_s3: str
    diretorio_metastore: str
    formato_armazenamento: str
    propriedades: Mapping[str, str]


@final
class GerenciadorCatalogosTrino:
    """Valida arquivos de catálogo Trino em ./volumes/enl_trino_catalog e gera DDL Parquet."""

    def __init__(
        self,
        configuracao_sql: ConfiguracaoCamadaSql,
        diretorio_raiz: Path,
    ) -> None:
        self._config = configuracao_sql
        self._diretorio_raiz = diretorio_raiz.resolve()

    @staticmethod
    def _ler_arquivo_properties(caminho: Path) -> dict[str, str]:
        if not caminho.exists():
            raise ErroCatalogoTrino(
                f"Arquivo de catálogo Trino ausente: '{caminho}'."
            )
        propriedades: dict[str, str] = {}
        for linha_bruta in caminho.read_text(encoding="utf-8").splitlines():
            linha = linha_bruta.strip()
            if not linha or linha.startswith("#"):
                continue
            if "=" not in linha:
                raise ErroCatalogoTrino(
                    f"Linha malformada em '{caminho}': '{linha}'."
                )
            chave, valor = linha.split("=", 1)
            propriedades[chave.strip()] = valor.strip()
        return propriedades

    def validar_catalogos_isolados(self) -> tuple[EspecificacaoCatalogoTrino, ...]:
        """Valida que enl_silver e enl_gold existem em ./volumes/enl_trino_catalog sem colisão."""
        pasta_enl = (
            self._diretorio_raiz / self._config.diretorio_catalogos_trino
        ).resolve()
        pasta_legada = (self._diretorio_raiz / "trino_catalog").resolve()

        if pasta_enl == pasta_legada:
            raise ErroCatalogoTrino(
                "O diretório de catálogos Trino do ENL não pode colidir com './trino_catalog'."
            )

        catalogos_validados: list[EspecificacaoCatalogoTrino] = []
        for nome_cat in self._config.catalogos_obrigatorios:
            if not nome_cat.startswith("enl_"):
                raise ErroCatalogoTrino(
                    f"Catálogo '{nome_cat}' inválido: deve usar prefixo 'enl_'."
                )
            arquivo_prop = pasta_enl / f"{nome_cat}.properties"
            props = self._ler_arquivo_properties(arquivo_prop)

            conector = props.get("connector.name", "")
            endpoint = props.get("s3.endpoint", "")
            metastore_dir = props.get("hive.metastore.catalog.dir", "")
            formato = props.get("hive.storage-format", "")

            if not conector or endpoint != "http://enl_storage:9000":
                raise ErroCatalogoTrino(
                    f"Catálogo '{nome_cat}' deve apontar para 'http://enl_storage:9000'."
                )
            if formato != "PARQUET":
                raise ErroCatalogoTrino(
                    f"Catálogo '{nome_cat}' deve declarar hive.storage-format=PARQUET."
                )

            catalogos_validados.append(
                EspecificacaoCatalogoTrino(
                    nome_catalogo=nome_cat,
                    conector=conector,
                    endpoint_s3=endpoint,
                    diretorio_metastore=metastore_dir,
                    formato_armazenamento=formato,
                    propriedades=props,
                )
            )

        return tuple(catalogos_validados)

    def gerar_ddl_tabelas_trino(self) -> dict[str, str]:
        """Gera instruções CREATE SCHEMA e CREATE TABLE consultáveis pelo Trino em Parquet S3."""
        cat_s = self._config.catalogo_silver
        sch_s = self._config.schema_silver
        cat_g = self._config.catalogo_gold
        sch_g = self._config.schema_gold

        return {
            f"{cat_s}.{sch_s}": (
                f"CREATE SCHEMA IF NOT EXISTS {cat_s}.{sch_s} "
                "WITH (location = 's3://enl-silver/noticias_limpas')"
            ),
            f"{cat_s}.{sch_s}.silver_noticias_limpas": (
                f"CREATE TABLE IF NOT EXISTS {cat_s}.{sch_s}.silver_noticias_limpas ("
                "dedup_hash VARCHAR, batch_id VARCHAR, feed_id VARCHAR, guid VARCHAR, "
                "title VARCHAR, canonical_url VARCHAR, summary VARCHAR, "
                "primary_category VARCHAR, language_code VARCHAR, "
                "published_at_utc TIMESTAMP(3) WITH TIME ZONE, "
                "collected_at_utc TIMESTAMP(3) WITH TIME ZONE, "
                "processed_at_utc TIMESTAMP(3) WITH TIME ZONE"
                ") WITH (format = 'PARQUET', "
                "external_location = 's3://enl-silver/silver/noticias_limpas')"
            ),
            f"{cat_g}.{sch_g}": (
                f"CREATE SCHEMA IF NOT EXISTS {cat_g}.{sch_g} "
                "WITH (location = 's3://enl-gold/marts_analiticos')"
            ),
            f"{cat_g}.{sch_g}.mart_volume_diario": (
                f"CREATE TABLE IF NOT EXISTS {cat_g}.{sch_g}.mart_volume_diario ("
                "date_key INTEGER, full_date_iso VARCHAR, total_news BIGINT, "
                "distinct_sources BIGINT, distinct_categories BIGINT"
                ") WITH (format = 'PARQUET', "
                "external_location = 's3://enl-gold/gold/marts/mart_volume_diario')"
            ),
            f"{cat_g}.{sch_g}.mart_desempenho_fontes": (
                f"CREATE TABLE IF NOT EXISTS {cat_g}.{sch_g}.mart_desempenho_fontes ("
                "feed_id VARCHAR, total_batches BIGINT, total_accepted_news BIGINT, "
                "total_quarantined BIGINT, total_deduplicated BIGINT, acceptance_rate DOUBLE"
                ") WITH (format = 'PARQUET', "
                "external_location = 's3://enl-gold/gold/marts/mart_desempenho_fontes')"
            ),
            f"{cat_g}.{sch_g}.mart_distribuicao_categorias": (
                f"CREATE TABLE IF NOT EXISTS {cat_g}.{sch_g}.mart_distribuicao_categorias ("
                "category_name VARCHAR, total_news BIGINT, percentage_share DOUBLE"
                ") WITH (format = 'PARQUET', "
                "external_location = 's3://enl-gold/gold/marts/mart_distribuicao_categorias')"
            ),
            f"{cat_g}.{sch_g}.mart_frescor_ingestao": (
                f"CREATE TABLE IF NOT EXISTS {cat_g}.{sch_g}.mart_frescor_ingestao ("
                "feed_id VARCHAR, latest_published_at_utc VARCHAR, "
                "latest_collected_at_utc VARCHAR, avg_ingestion_lag_seconds DOUBLE, "
                "max_ingestion_lag_seconds DOUBLE"
                ") WITH (format = 'PARQUET', "
                "external_location = 's3://enl-gold/gold/marts/mart_frescor_ingestao')"
            ),
            f"{cat_g}.{sch_g}.mart_qualidade_dados": (
                f"CREATE TABLE IF NOT EXISTS {cat_g}.{sch_g}.mart_qualidade_dados ("
                "batch_id VARCHAR, pass_rate DOUBLE, total_valid_records BIGINT, "
                "total_quarantined_records BIGINT, quality_status VARCHAR"
                ") WITH (format = 'PARQUET', "
                "external_location = 's3://enl-gold/gold/marts/mart_qualidade_dados')"
            ),
        }

