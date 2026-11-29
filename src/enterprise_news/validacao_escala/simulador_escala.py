"""Simulador de escala para 1..100 feeds RSS com falhas injetadas, retries, DLQ e métricas."""

import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import final

from enterprise_news.execucao_celery.orquestrador_ingestao import OrquestradorIngestaoRss
from enterprise_news.gestao_configuracao.configuracao_rss import (
    ConfiguracaoFeedRss,
    ConfiguracaoRss,
)
from enterprise_news.ingestao_rss.coletor_feed import ColetorFeedRss
from enterprise_news.ingestao_rss.limitador_taxa import LimitadorTaxaDominio
from enterprise_news.ingestao_rss.transporte_http import RespostaHttpBruta
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroTransporteHttpRss
from enterprise_news.persistencia_operacional.modelos_operacionais import StatusExecucaoFeed
from enterprise_news.persistencia_operacional.repositorio_sql import (
    RepositorioOperacionalSql,
)


@final
class TransporteSimuladoEscalaRss:
    """Transporte HTTP determinístico para simulação de 100 feeds RSS e cenários de falha."""

    def __init__(
        self,
        respostas_por_url: Mapping[str, list[RespostaHttpBruta | Exception]],
    ) -> None:
        self._filas: dict[str, list[RespostaHttpBruta | Exception]] = {
            url: list(seq) for url, seq in respostas_por_url.items()
        }

    def buscar_recurso(
        self,
        url: str,
        cabecalhos: Mapping[str, str],
        tempo_limite_segundos: int,
    ) -> RespostaHttpBruta:
        _ = (cabecalhos, tempo_limite_segundos)
        fila = self._filas.get(url, [])
        if not fila:
            raise ErroTransporteHttpRss(
                f"Sem resposta simulada disponível para '{url}'.",
                codigo_http=503,
            )
        item = fila.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@final
@dataclass(frozen=True)
class RelatorioEscalaCemFeeds:
    """Métricas reais medidas durante a simulação de 100 feeds RSS."""

    total_feeds_configurados: int
    total_feeds_elegiveis: int
    feeds_sucesso_200: int
    feeds_nao_modificados_304: int
    feeds_recuperados_apos_retry: int
    feeds_encaminhados_dlq: int
    total_noticias_unicas_inseridas: int
    total_duplicadas_idempotencia: int
    duracao_execucao_segundos: float
    throughput_feeds_por_segundo: float


@final
class SimuladorEscalaFeeds:
    """Gera e executa bateria de escala de 100 feeds RSS com verificação de idempotência."""

    CATEGORIAS_SIMULADAS: tuple[str, ...] = (
        "economia",
        "tecnologia",
        "politica",
        "educacao",
        "ciencia",
    )

    @classmethod
    def gerar_xml_feed_sintetico(
        cls,
        indice_feed: int,
        categoria: str,
    ) -> str:
        """Gera payload XML RSS 2.0 válido com 2 notícias únicas para o feed informado."""
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>G1 Fixture Feed {indice_feed:03d}</title>
    <link>https://g1.globo.com/rss/feed-{indice_feed:03d}/</link>
    <description>Fixture de escala para feed {indice_feed:03d}</description>
    <item>
      <title>Notícia {indice_feed:03d}-A sobre {categoria} no Brasil</title>
      <link>https://g1.globo.com/{categoria}/noticia-{indice_feed:03d}-a.ghtml</link>
      <guid>guid-escala-{indice_feed:03d}-a</guid>
      <pubDate>Sat, 28 Nov 2026 12:00:00 +0000</pubDate>
      <description>Resumo analítico da notícia A do feed {indice_feed:03d}.</description>
      <category>{categoria}</category>
    </item>
    <item>
      <title>Notícia {indice_feed:03d}-B sobre {categoria} e inovação</title>
      <link>https://g1.globo.com/{categoria}/noticia-{indice_feed:03d}-b.ghtml</link>
      <guid>guid-escala-{indice_feed:03d}-b</guid>
      <pubDate>Sat, 28 Nov 2026 12:01:00 +0000</pubDate>
      <description>Resumo analítico da notícia B do feed {indice_feed:03d}.</description>
      <category>{categoria}</category>
    </item>
  </channel>
</rss>"""

    @classmethod
    def executar_simulacao_cem_feeds(
        cls,
        quantidade_feeds: int = 100,
    ) -> tuple[RelatorioEscalaCemFeeds, tuple[dict[str, object], ...]]:
        """Executa bateria de 100 feeds (90 diretos, 5 com retry, 3 com 304, 2 para DLQ)."""
        feeds: list[ConfiguracaoFeedRss] = []
        respostas_por_url: dict[str, list[RespostaHttpBruta | Exception]] = {}
        registros_bronze_gerados: list[dict[str, object]] = []

        for idx in range(1, quantidade_feeds + 1):
            cat = cls.CATEGORIAS_SIMULADAS[(idx - 1) % len(cls.CATEGORIAS_SIMULADAS)]
            feed_id = f"g1_feed_{idx:03d}"
            url = f"https://g1.globo.com/rss/{cat}/feed_{idx:03d}.xml"
            feeds.append(
                ConfiguracaoFeedRss(
                    identificador=feed_id,
                    nome=f"G1 — Feed Simulado {idx:03d}",
                    url=url,
                    habilitado=True,
                    categoria=cat,
                    idioma="pt-BR",
                    intervalo_minutos=60,
                )
            )
            xml_valido = cls.gerar_xml_feed_sintetico(idx, cat)

            if idx <= 90:
                respostas_por_url[url] = [
                    RespostaHttpBruta(200, xml_valido, {"ETag": f'"etag-{idx}"'}),
                    RespostaHttpBruta(200, xml_valido, {"ETag": f'"etag-{idx}"'}),
                ]
            elif idx <= 95:
                # 5 feeds que falham na 1ª tentativa (429/503) e recuperam na 2ª tentativa
                respostas_por_url[url] = [
                    RespostaHttpBruta(503, "Temporary Error", {}),
                    RespostaHttpBruta(200, xml_valido, {"ETag": f'"etag-{idx}"'}),
                    RespostaHttpBruta(200, xml_valido, {"ETag": f'"etag-{idx}"'}),
                ]
            elif idx <= 98:
                # 3 feeds que respondem 304 Not Modified
                respostas_por_url[url] = [
                    RespostaHttpBruta(304, "", {"ETag": f'"etag-{idx}"'}),
                    RespostaHttpBruta(304, "", {"ETag": f'"etag-{idx}"'}),
                ]
            else:
                # 2 feeds com falha persistente que esgotam as 3 tentativas e vão para DLQ
                respostas_por_url[url] = [
                    RespostaHttpBruta(502, "Bad Gateway", {}),
                    RespostaHttpBruta(502, "Bad Gateway", {}),
                    RespostaHttpBruta(502, "Bad Gateway", {}),
                ]

            if idx <= 95:
                for sufixo in ("a", "b"):
                    registros_bronze_gerados.append(
                        {
                            "batch_id": f"lote_escala_{idx:03d}",
                            "feed_id": feed_id,
                            "guid": f"guid-escala-{idx:03d}-{sufixo}",
                            "title": f"Notícia {idx:03d}-{sufixo.upper()} sobre {cat}",
                            "link": (
                                f"https://g1.globo.com/{cat}/"
                                f"noticia-{idx:03d}-{sufixo}.ghtml"
                            ),
                            "summary": f"Resumo analítico {idx:03d}-{sufixo}.",
                            "categories": [cat],
                            "published_at_utc": "2026-11-28T12:00:00+00:00",
                            "collected_at_utc": "2026-11-28T12:01:00+00:00",
                            "dedup_hash": f"hash_escala_{idx:03d}_{sufixo}",
                        }
                    )

        config_rss = ConfiguracaoRss(
            fonte="g1",
            habilitado=True,
            intervalo_padrao_minutos=60,
            tempo_limite_segundos=10,
            maximo_tentativas=3,
            recuo_tentativa_segundos=5,
            fila_celery="enl.rss.ingestion",
            feeds=tuple(feeds),
            limite_requisicoes_por_minuto=5000,
            capacidade_maxima_feeds=100,
        )

        transporte = TransporteSimuladoEscalaRss(respostas_por_url)
        limitador = LimitadorTaxaDominio(maximo_requisicoes_por_minuto=5000)
        coletor = ColetorFeedRss(config_rss, transporte, limitador)
        repositorio = RepositorioOperacionalSql(":memory:")
        orquestrador = OrquestradorIngestaoRss(
            configuracao_rss=config_rss,
            coletor_rss=coletor,
            repositorio_operacional=repositorio,
            gerador_jitter=lambda minimo, maximo: round((minimo + maximo) / 2.0, 3),
        )

        inicio_t = time.perf_counter()
        relatorio_lote = orquestrador.despachar_grupo_feeds_elegiveis()
        duracao_seg = max(0.0001, time.perf_counter() - inicio_t)

        # Reexecuta o feed 1 para medir idempotência (0 novas inserções, 2 duplicadas)
        reexec_feed_1 = orquestrador.executar_tarefa_feed("g1_feed_001")

        sucessos_200 = sum(
            1
            for r in relatorio_lote.resultados_por_feed
            if r.status == StatusExecucaoFeed.SUCESSO
        )
        nao_mod_304 = sum(
            1
            for r in relatorio_lote.resultados_por_feed
            if r.status == StatusExecucaoFeed.NAO_MODIFICADO_304
        )
        recuperados_retry = sum(
            1
            for r in relatorio_lote.resultados_por_feed
            if r.status == StatusExecucaoFeed.SUCESSO and r.tentativas_executadas > 1
        )
        enviados_dlq = sum(
            1
            for r in relatorio_lote.resultados_por_feed
            if r.status == StatusExecucaoFeed.ENVIADO_DLQ and r.encaminhado_dlq
        )
        noticias_inseridas = sum(
            r.noticias_inseridas for r in relatorio_lote.resultados_por_feed
        )

        relatorio_escala = RelatorioEscalaCemFeeds(
            total_feeds_configurados=relatorio_lote.total_feeds_configurados,
            total_feeds_elegiveis=relatorio_lote.total_feeds_elegiveis,
            feeds_sucesso_200=sucessos_200,
            feeds_nao_modificados_304=nao_mod_304,
            feeds_recuperados_apos_retry=recuperados_retry,
            feeds_encaminhados_dlq=enviados_dlq,
            total_noticias_unicas_inseridas=noticias_inseridas,
            total_duplicadas_idempotencia=reexec_feed_1.noticias_duplicadas,
            duracao_execucao_segundos=round(duracao_seg, 4),
            throughput_feeds_por_segundo=round(
                relatorio_lote.total_feeds_elegiveis / duracao_seg, 2
            ),
        )
        return relatorio_escala, tuple(registros_bronze_gerados)
