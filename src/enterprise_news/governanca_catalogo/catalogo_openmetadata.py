"""Catalogador de ativos, glossário e grafo de linhagem ponta a ponta para OpenMetadata."""

from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import final

from enterprise_news.gestao_configuracao.configuracao_governanca import (
    ConfiguracaoGovernanca,
    TermoGlossario,
)
from enterprise_news.persistencia_operacional.modelos_operacionais import obter_utc_agora


@final
@dataclass(frozen=True)
class AtivoCatalogado:
    """Ativo de dados registrado no OpenMetadata com owner, domínio e classificação LGPD."""

    fqn: str
    tipo_ativo: str
    owner: str
    dominio: str
    classificacao_lgpd: str
    sincronizado_em_utc: datetime


@final
@dataclass(frozen=True)
class ArestaLinhagem:
    """Aresta direcionada de linhagem entre dois ativos no grafo do OpenMetadata."""

    origem_fqn: str
    destino_fqn: str
    pipeline_responsavel: str


@final
@dataclass(frozen=True)
class RelatorioSincronizacaoCatalogo:
    """Resumo auditável da sincronização de catálogo, glossário e linhagem no OpenMetadata."""

    nome_glossario: str
    termos_publicados: tuple[TermoGlossario, ...]
    ativos_registrados: tuple[AtivoCatalogado, ...]
    arestas_linhagem: tuple[ArestaLinhagem, ...]
    caminho_completo_verificado: bool
    sincronizado_em_utc: datetime


@final
class CatalogadorAtivosOpenMetadata:
    """Sincroniza ativos, glossário de negócio e grafo de linhagem RSS → Superset."""

    def __init__(self, configuracao_governanca: ConfiguracaoGovernanca) -> None:
        self._config = configuracao_governanca
        self._adjacencia: dict[str, set[str]] = defaultdict(set)

    def sincronizar_catalogo_e_linhagem(
        self,
        momento_sincronizacao_utc: datetime | None = None,
    ) -> RelatorioSincronizacaoCatalogo:
        """Cataloga os 19 ativos obrigatórios, publica o glossário e constrói a linhagem."""
        instante_utc = self._normalizar_utc(momento_sincronizacao_utc)
        ativos = tuple(
            AtivoCatalogado(
                fqn=fqn,
                tipo_ativo=self._inferir_tipo_ativo(fqn),
                owner=self._config.owner_padrao,
                dominio=self._config.dominio_governanca,
                classificacao_lgpd=self._inferir_classificacao_lgpd(fqn),
                sincronizado_em_utc=instante_utc,
            )
            for fqn in self._config.ativos_obrigatorios
        )

        arestas = self._construir_arestas_linhagem()
        self._adjacencia.clear()
        for aresta in arestas:
            self._adjacencia[aresta.origem_fqn].add(aresta.destino_fqn)

        caminho_completo = self.verificar_caminho_linhagem(
            "rss.g1_feeds",
            "superset.dashboards_analiticos",
        )

        return RelatorioSincronizacaoCatalogo(
            nome_glossario=self._config.nome_glossario,
            termos_publicados=self._config.termos_glossario,
            ativos_registrados=ativos,
            arestas_linhagem=arestas,
            caminho_completo_verificado=caminho_completo,
            sincronizado_em_utc=instante_utc,
        )

    def verificar_caminho_linhagem(self, origem_fqn: str, destino_fqn: str) -> bool:
        """Verifica via BFS se existe caminho direcionado de linhagem entre origem e destino."""
        if origem_fqn == destino_fqn:
            return True

        visitados: set[str] = {origem_fqn}
        fila: deque[str] = deque([origem_fqn])

        while fila:
            atual = fila.popleft()
            for vizinho in self._adjacencia.get(atual, ()):
                if vizinho == destino_fqn:
                    return True
                if vizinho not in visitados:
                    visitados.add(vizinho)
                    fila.append(vizinho)
        return False

    def validar_sequencia_ativos(self, ativos: Sequence[AtivoCatalogado]) -> bool:
        """Valida que todos os ativos obrigatórios foram registrados sem duplicatas."""
        fqns_registrados = [ativo.fqn for ativo in ativos]
        if len(fqns_registrados) != len(set(fqns_registrados)):
            return False
        return set(self._config.ativos_obrigatorios).issubset(set(fqns_registrados))

    def _construir_arestas_linhagem(self) -> tuple[ArestaLinhagem, ...]:
        pipeline = self._config.servico_pipeline_orquestracao
        silver = "trino.enl_silver.noticias_limpas.silver_noticias_limpas"
        bronze = "s3.enl_bronze.payload_bruto"
        marts = (
            "trino.enl_gold.marts_analiticos.mart_volume_diario",
            "trino.enl_gold.marts_analiticos.mart_desempenho_fontes",
            "trino.enl_gold.marts_analiticos.mart_distribuicao_categorias",
            "trino.enl_gold.marts_analiticos.mart_frescor_ingestao",
            "trino.enl_gold.marts_analiticos.mart_qualidade_dados",
        )
        dims_fatos = (
            "trino.enl_gold.marts_analiticos.dim_source",
            "trino.enl_gold.marts_analiticos.dim_date",
            "trino.enl_gold.marts_analiticos.dim_category",
            "trino.enl_gold.marts_analiticos.dim_language",
            "trino.enl_gold.marts_analiticos.fact_news",
            "trino.enl_gold.marts_analiticos.fact_feed_execution",
            "trino.enl_gold.marts_analiticos.fact_data_quality",
        )

        pares: list[tuple[str, str]] = [
            ("rss.g1_feeds", "postgres.enl_operacional.enl_controle_feeds"),
            ("rss.g1_feeds", bronze),
            (bronze, "postgres.enl_operacional.enl_bronze_lotes"),
            (bronze, "s3.enl_quarentena.registros_isolados"),
            (bronze, silver),
        ]
        for ativo_gold in dims_fatos:
            pares.append((silver, ativo_gold))

        pares.extend(
            [
                ("trino.enl_gold.marts_analiticos.fact_news", marts[0]),
                ("trino.enl_gold.marts_analiticos.fact_feed_execution", marts[1]),
                ("trino.enl_gold.marts_analiticos.fact_news", marts[2]),
                ("trino.enl_gold.marts_analiticos.fact_news", marts[3]),
                ("trino.enl_gold.marts_analiticos.fact_data_quality", marts[4]),
            ]
        )
        for mart in marts:
            pares.append((mart, "superset.dashboards_analiticos"))

        return tuple(
            ArestaLinhagem(
                origem_fqn=origem,
                destino_fqn=destino,
                pipeline_responsavel=pipeline,
            )
            for origem, destino in pares
        )

    @staticmethod
    def _inferir_tipo_ativo(fqn: str) -> str:
        prefixo = fqn.split(".", maxsplit=1)[0]
        mapa_tipos = {
            "rss": "feed_externo",
            "postgres": "tabela_operacional",
            "s3": "bucket_storage",
            "trino": "tabela_analitica",
            "superset": "dashboard_bi",
        }
        return mapa_tipos.get(prefixo, "ativo_generico")

    @staticmethod
    def _inferir_classificacao_lgpd(fqn: str) -> str:
        if fqn.startswith(("postgres.", "s3.enl_quarentena")):
            return "METADADO_TECNICO"
        return "DADO_PUBLICO_EDITORIAL"

    @staticmethod
    def _normalizar_utc(momento: datetime | None) -> datetime:
        if momento is None:
            return obter_utc_agora()
        if momento.tzinfo is None:
            return momento.replace(tzinfo=UTC)
        return momento.astimezone(UTC)
