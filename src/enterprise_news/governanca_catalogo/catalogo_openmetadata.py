"""Catálogo de ativos de dados, glossário e linhagem ponta a ponta para OpenMetadata."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import final

from enterprise_news.gestao_configuracao.configuracao_governanca import (
    ConfiguracaoGovernanca,
    TermoGlossarioNegocio,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroCatalogoOpenMetadata


@final
@dataclass(frozen=True)
class AtivoCatalogadoOpenMetadata:
    """Representa um ativo catalogado no OpenMetadata (tabela, bucket, feed ou dashboard)."""

    fqn: str
    tipo_ativo: str
    servico_origem: str
    owner: str
    dominio: str
    classificacao_lgpd: str
    termos_glossario: tuple[str, ...]
    catalogado_em_utc: datetime


@final
@dataclass(frozen=True)
class ArestaLinhagemOpenMetadata:
    """Representa uma aresta de linhagem direcionada entre dois ativos catalogados."""

    ativo_origem_fqn: str
    ativo_destino_fqn: str
    pipeline_transformacao: str
    descricao_fluxo: str


@final
@dataclass(frozen=True)
class RelatorioCatalogoOpenMetadata:
    """Relatório consolidado da sincronização de ativos, glossário e linhagem no OpenMetadata."""

    api_url: str
    nome_glossario: str
    termos_publicados: tuple[TermoGlossarioNegocio, ...]
    ativos_registrados: tuple[AtivoCatalogadoOpenMetadata, ...]
    arestas_linhagem: tuple[ArestaLinhagemOpenMetadata, ...]
    caminho_completo_verificado: bool


@final
class CatalogadorAtivosOpenMetadata:
    """Serviço de catalogação de ativos, glossário e linhagem RSS -> Bronze -> Silver -> Gold."""

    def __init__(self, configuracao_governanca: ConfiguracaoGovernanca) -> None:
        self._config = configuracao_governanca
        self._ativos: dict[str, AtivoCatalogadoOpenMetadata] = {}
        self._arestas: list[ArestaLinhagemOpenMetadata] = []

    def _inferir_tipo_e_servico(self, fqn: str) -> tuple[str, str, str]:
        prefixo = fqn.split(".", 1)[0]
        if prefixo == "rss":
            return "topic", "g1_rss_syndication", "DADO_PUBLICO_EDITORIAL"
        if prefixo == "postgres":
            return (
                "table",
                self._config.servico_banco_operacional,
                "METADADO_TECNICO",
            )
        if prefixo == "s3":
            return (
                "container",
                self._config.servico_storage_lakehouse,
                "DADO_PUBLICO_EDITORIAL",
            )
        if prefixo == "trino":
            return (
                "table",
                self._config.servico_trino_analitico,
                "DADO_PUBLICO_EDITORIAL",
            )
        if prefixo == "superset":
            return "dashboard", "enl_superset_bi", "DADO_PUBLICO_EDITORIAL"
        raise ErroCatalogoOpenMetadata(
            f"Prefixo de ativo desconhecido no FQN '{fqn}'."
        )

    def sincronizar_catalogo_e_linhagem(
        self,
        momento_sincronizacao_utc: datetime | None = None,
    ) -> RelatorioCatalogoOpenMetadata:
        """Registra glossário, ativos obrigatórios e linhagem explícita ponta a ponta."""
        agora_utc = (
            momento_sincronizacao_utc.astimezone(UTC)
            if momento_sincronizacao_utc is not None
            else datetime.now(tz=UTC)
        )

        ids_termos = tuple(t.identificador for t in self._config.termos_glossario)
        if not ids_termos:
            raise ErroCatalogoOpenMetadata("O glossário não possui termos configurados.")

        self._ativos.clear()
        for fqn in self._config.ativos_obrigatorios:
            tipo_ativo, servico, classif = self._inferir_tipo_e_servico(fqn)
            self._ativos[fqn] = AtivoCatalogadoOpenMetadata(
                fqn=fqn,
                tipo_ativo=tipo_ativo,
                servico_origem=servico,
                owner=self._config.owner_padrao,
                dominio=self._config.dominio_governanca,
                classificacao_lgpd=classif,
                termos_glossario=ids_termos,
                catalogado_em_utc=agora_utc,
            )

        self._construir_arestas_linhagem_padrao()
        caminho_valido = self.verificar_caminho_linhagem(
            origem_fqn="rss.g1_feeds",
            destino_fqn="superset.dashboards_analiticos",
        )
        if not caminho_valido:
            raise ErroCatalogoOpenMetadata(
                "Linhagem incompleta entre 'rss.g1_feeds' e 'superset.dashboards_analiticos'."
            )

        return RelatorioCatalogoOpenMetadata(
            api_url=self._config.api_url_openmetadata,
            nome_glossario=self._config.nome_glossario,
            termos_publicados=self._config.termos_glossario,
            ativos_registrados=tuple(self._ativos.values()),
            arestas_linhagem=tuple(self._arestas),
            caminho_completo_verificado=caminho_valido,
        )

    def _registrar_aresta(
        self,
        origem: str,
        destino: str,
        pipeline: str,
        descricao: str,
    ) -> None:
        if origem not in self._ativos or destino not in self._ativos:
            raise ErroCatalogoOpenMetadata(
                f"Aresta de linhagem inválida: '{origem}' -> '{destino}' exige ativos catalogados."
            )
        self._arestas.append(
            ArestaLinhagemOpenMetadata(
                ativo_origem_fqn=origem,
                ativo_destino_fqn=destino,
                pipeline_transformacao=pipeline,
                descricao_fluxo=descricao,
            )
        )

    def _construir_arestas_linhagem_padrao(self) -> None:
        self._arestas.clear()
        pipe = self._config.servico_pipeline_orquestracao
        silver_tbl = "trino.enl_silver.noticias_limpas.silver_noticias_limpas"

        # 1. RSS -> Controle Operacional e Bronze S3
        self._registrar_aresta(
            "rss.g1_feeds",
            "postgres.enl_operacional.enl_controle_feeds",
            pipe,
            "Coleta HTTP condicional e controle de ETag/locks no PostgreSQL operacional.",
        )
        self._registrar_aresta(
            "rss.g1_feeds",
            "s3.enl_bronze.payload_bruto",
            pipe,
            "Persistência idempotente do payload XML bruto e itens na camada Bronze S3.",
        )
        self._registrar_aresta(
            "s3.enl_bronze.payload_bruto",
            "postgres.enl_operacional.enl_bronze_lotes",
            pipe,
            "Checkpoint transacional de lotes Bronze.",
        )

        # 2. Bronze -> Quarentena e Silver
        self._registrar_aresta(
            "s3.enl_bronze.payload_bruto",
            "s3.enl_quarentena.registros_isolados",
            pipe,
            "Isolamento de payloads ou registros reprovados nas regras de qualidade.",
        )
        self._registrar_aresta(
            "s3.enl_bronze.payload_bruto",
            silver_tbl,
            pipe,
            "Job PySpark Bronze -> Silver (limpeza, URL canônica, deduplicação e Parquet).",
        )

        # 3. Silver -> Dimensões e Fatos Gold
        ativos_dim_fato = (
            "trino.enl_gold.marts_analiticos.dim_source",
            "trino.enl_gold.marts_analiticos.dim_date",
            "trino.enl_gold.marts_analiticos.dim_category",
            "trino.enl_gold.marts_analiticos.dim_language",
            "trino.enl_gold.marts_analiticos.fact_news",
            "trino.enl_gold.marts_analiticos.fact_feed_execution",
            "trino.enl_gold.marts_analiticos.fact_data_quality",
        )
        for destino_gold in ativos_dim_fato:
            self._registrar_aresta(
                silver_tbl,
                destino_gold,
                pipe,
                "Modelagem dimensional PySpark Silver -> Gold em Parquet S3.",
            )

        # 4. Fatos/Dimensões Gold -> 5 Data Marts dbt/Trino -> Superset
        marts = (
            "trino.enl_gold.marts_analiticos.mart_volume_diario",
            "trino.enl_gold.marts_analiticos.mart_desempenho_fontes",
            "trino.enl_gold.marts_analiticos.mart_distribuicao_categorias",
            "trino.enl_gold.marts_analiticos.mart_frescor_ingestao",
            "trino.enl_gold.marts_analiticos.mart_qualidade_dados",
        )
        for mart_fqn in marts:
            self._registrar_aresta(
                "trino.enl_gold.marts_analiticos.fact_news",
                mart_fqn,
                pipe,
                "Transformação SQL dbt Core / Trino para Data Mart analítico.",
            )
            self._registrar_aresta(
                mart_fqn,
                "superset.dashboards_analiticos",
                pipe,
                "Consumo BI nos dashboards executivos do Apache Superset.",
            )

    def verificar_caminho_linhagem(self, origem_fqn: str, destino_fqn: str) -> bool:
        """Realiza busca em largura (BFS) para comprovar conectividade na linhagem."""
        visitados: set[str] = set()
        fila: list[str] = [origem_fqn]

        adjacencia: dict[str, list[str]] = {}
        for aresta in self._arestas:
            adjacencia.setdefault(aresta.ativo_origem_fqn, []).append(
                aresta.ativo_destino_fqn
            )

        while fila:
            atual = fila.pop(0)
            if atual == destino_fqn:
                return True
            if atual in visitados:
                continue
            visitados.add(atual)
            for vizinho in adjacencia.get(atual, []):
                if vizinho not in visitados:
                    fila.append(vizinho)
        return False

    @staticmethod
    def validar_sequencia_ativos(ativos: Sequence[AtivoCatalogadoOpenMetadata]) -> bool:
        """Verifica se todos os ativos possuem owner, domínio e classificação LGPD."""
        return all(
            bool(a.owner and a.dominio and a.classificacao_lgpd and a.termos_glossario)
            for a in ativos
        )

