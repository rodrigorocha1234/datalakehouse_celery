"""Gerenciador e validador de catálogos Trino isolados e geração de DDL Parquet."""

from dataclasses import dataclass
from pathlib import Path
from typing import final

from enterprise_news.gestao_configuracao.configuracao_sql import ConfiguracaoSql
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroCatalogoTrino


@final
@dataclass(frozen=True)
class CatalogoTrinoValidado:
    """Metadados validados de um arquivo `.properties` de catálogo Trino."""

    nome_catalogo: str
    conector: str
    endpoint_s3: str
    formato_armazenamento: str
    diretorio_metastore: str


@final
class GerenciadorCatalogosTrino:
    """Valida catálogos Trino exclusivos (`enl_silver`, `enl_gold`) e gera DDLs Parquet."""

    def __init__(self, configuracao_sql: ConfiguracaoSql, diretorio_raiz: Path) -> None:
        self._config = configuracao_sql
        self._diretorio_raiz = diretorio_raiz.resolve()

    def validar_catalogos_isolados(self) -> tuple[CatalogoTrinoValidado, ...]:
        """Valida a existência e as propriedades S3/Parquet dos catálogos obrigatórios."""
        pasta_catalogos = (
            self._diretorio_raiz / self._config.diretorio_catalogos_trino
        ).resolve()
        if not pasta_catalogos.exists() or not pasta_catalogos.is_dir():
            raise ErroCatalogoTrino(
                f"Diretório de catálogos Trino não encontrado: '{pasta_catalogos}'."
            )

        catalogos_validados: list[CatalogoTrinoValidado] = []
        for nome_catalogo in self._config.catalogos_obrigatorios:
            if not nome_catalogo.startswith("enl_"):
                raise ErroCatalogoTrino(
                    f"Catálogo Trino '{nome_catalogo}' deve começar com prefixo 'enl_'."
                )
            arquivo_prop = pasta_catalogos / f"{nome_catalogo}.properties"
            if not arquivo_prop.exists() or not arquivo_prop.is_file():
                raise ErroCatalogoTrino(
                    f"Catálogo Trino obrigatório ausente: '{arquivo_prop}'."
                )

            propriedades = self._ler_arquivo_properties(arquivo_prop)
            conector = propriedades.get("connector.name", "")
            endpoint_s3 = propriedades.get("s3.endpoint", "")
            formato = propriedades.get("hive.storage-format", "")
            metastore = propriedades.get("hive.metastore.catalog.dir", "")

            if not conector or not endpoint_s3 or formato.upper() != "PARQUET":
                raise ErroCatalogoTrino(
                    f"Catálogo Trino '{nome_catalogo}' mal configurado: "
                    "verifique connector.name, s3.endpoint e hive.storage-format=PARQUET."
                )

            catalogos_validados.append(
                CatalogoTrinoValidado(
                    nome_catalogo=nome_catalogo,
                    conector=conector,
                    endpoint_s3=endpoint_s3,
                    formato_armazenamento=formato.upper(),
                    diretorio_metastore=metastore,
                )
            )

        return tuple(catalogos_validados)

    def gerar_ddl_tabelas_trino(self) -> dict[str, str]:
        """Gera instruções CREATE TABLE externas compatíveis com Trino/Parquet no S3."""
        cat_silver = f"{self._config.catalogo_silver}.{self._config.schema_silver}"
        cat_gold = f"{self._config.catalogo_gold}.{self._config.schema_gold}"

        return {
            f"{cat_silver}.silver_noticias_limpas": (
                f"CREATE TABLE IF NOT EXISTS {cat_silver}.silver_noticias_limpas (\n"
                "    dedup_hash VARCHAR,\n"
                "    batch_id VARCHAR,\n"
                "    feed_id VARCHAR,\n"
                "    guid VARCHAR,\n"
                "    title VARCHAR,\n"
                "    canonical_url VARCHAR,\n"
                "    summary VARCHAR,\n"
                "    primary_category VARCHAR,\n"
                "    language_code VARCHAR,\n"
                "    published_at_utc VARCHAR,\n"
                "    collected_at_utc VARCHAR,\n"
                "    processed_at_utc VARCHAR\n"
                ") WITH (\n"
                "    format = 'PARQUET',\n"
                "    external_location = 's3://enl-silver/silver/noticias_limpas/'\n"
                ");"
            ),
            f"{cat_gold}.mart_volume_diario": (
                f"CREATE TABLE IF NOT EXISTS {cat_gold}.mart_volume_diario (\n"
                "    date_key INTEGER,\n"
                "    full_date_iso VARCHAR,\n"
                "    total_news BIGINT,\n"
                "    distinct_sources BIGINT,\n"
                "    distinct_categories BIGINT\n"
                ") WITH (\n"
                "    format = 'PARQUET',\n"
                "    external_location = 's3://enl-gold/gold/marts/mart_volume_diario/'\n"
                ");"
            ),
            f"{cat_gold}.mart_desempenho_fontes": (
                f"CREATE TABLE IF NOT EXISTS {cat_gold}.mart_desempenho_fontes (\n"
                "    feed_id VARCHAR,\n"
                "    total_batches BIGINT,\n"
                "    total_accepted_news BIGINT,\n"
                "    total_quarantined BIGINT,\n"
                "    total_deduplicated BIGINT,\n"
                "    acceptance_rate DOUBLE\n"
                ") WITH (\n"
                "    format = 'PARQUET',\n"
                "    external_location = 's3://enl-gold/gold/marts/mart_desempenho_fontes/'\n"
                ");"
            ),
            f"{cat_gold}.mart_distribuicao_categorias": (
                f"CREATE TABLE IF NOT EXISTS {cat_gold}.mart_distribuicao_categorias (\n"
                "    category_name VARCHAR,\n"
                "    total_news BIGINT,\n"
                "    percentage_share DOUBLE\n"
                ") WITH (\n"
                "    format = 'PARQUET',\n"
                "    external_location = 's3://enl-gold/gold/marts/mart_distribuicao_categorias/'\n"
                ");"
            ),
            f"{cat_gold}.mart_frescor_ingestao": (
                f"CREATE TABLE IF NOT EXISTS {cat_gold}.mart_frescor_ingestao (\n"
                "    feed_id VARCHAR,\n"
                "    latest_published_at_utc VARCHAR,\n"
                "    latest_collected_at_utc VARCHAR,\n"
                "    avg_ingestion_lag_seconds DOUBLE,\n"
                "    max_ingestion_lag_seconds DOUBLE\n"
                ") WITH (\n"
                "    format = 'PARQUET',\n"
                "    external_location = 's3://enl-gold/gold/marts/mart_frescor_ingestao/'\n"
                ");"
            ),
            f"{cat_gold}.mart_qualidade_dados": (
                f"CREATE TABLE IF NOT EXISTS {cat_gold}.mart_qualidade_dados (\n"
                "    batch_id VARCHAR,\n"
                "    pass_rate DOUBLE,\n"
                "    total_valid_records BIGINT,\n"
                "    total_quarantined_records BIGINT,\n"
                "    quality_status VARCHAR\n"
                ") WITH (\n"
                "    format = 'PARQUET',\n"
                "    external_location = 's3://enl-gold/gold/marts/mart_qualidade_dados/'\n"
                ");"
            ),
        }

    @staticmethod
    def _ler_arquivo_properties(caminho: Path) -> dict[str, str]:
        propriedades: dict[str, str] = {}
        for linha in caminho.read_text(encoding="utf-8").splitlines():
            limpa = linha.strip()
            if not limpa or limpa.startswith("#") or "=" not in limpa:
                continue
            chave, valor = limpa.split("=", maxsplit=1)
            propriedades[chave.strip()] = valor.strip()
        return propriedades
