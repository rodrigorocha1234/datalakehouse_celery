"""Simulador de escala de 100 feeds RSS (isolamento, retries, 304, DLQ e idempotência)."""

import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, final

from enterprise_news.execucao_celery.orquestrador_ingestao import OrquestradorIngestaoRss
from enterprise_news.gestao_configuracao.configuracao_rss import (
    ConfiguracaoFeedRss,
    ConfiguracaoRss,
)
from enterprise_news.ingestao_rss.analisador_xml import AnalisadorXmlRss
from enterprise_news.ingestao_rss.coletor_feed import ColetorFeedRss
from enterprise_news.ingestao_rss.limitador_taxa import LimitadorTaxaDominio
from enterprise_news.ingestao_rss.transporte_http import RespostaHttpBruta
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroTransporteHttpRss
from enterprise_news.persistencia_operacional.modelos_operacionais import (
    StatusExecucaoFeed,
)
from enterprise_news.persistencia_operacional.repositorio_memoria import (
    RepositorioOperacionalMemoria,
)

CATEGORIAS_SIMULACAO: Final[tuple[str, ...]] = (
    "Economia",
    "Tecnologia",
    "Política",
    "Mundo",
    "Ciência",
)


@final
@dataclass(frozen=True)
class RelatorioSimulacaoEscala:
    """Métricas reais medidas durante a simulação de escala de N feeds RSS."""

    total_feeds_configurados: int
    total_feeds_elegiveis: int
    feeds_sucesso_200: int
    feeds_recuperados_apos_retry: int
    feeds_nao_modificados_304: int
    feeds_encaminhados_dlq: int
    total_noticias_unicas_inseridas: int
    total_duplicadas_idempotencia: int
    duracao_segundos: float
    throughput_feeds_por_segundo: float


@final
class _TransporteEscalaSimulado:
    """Transporte HTTP em memória para simulação determinística de escala."""

    def __init__(
        self,
        respostas_por_url: Mapping[str, list[RespostaHttpBruta]],
    ) -> None:
        self._respostas: dict[str, list[RespostaHttpBruta]] = {
            url: list(fila) for url, fila in respostas_por_url.items()
        }

    def buscar_recurso(
        self,
        url: str,
        cabecalhos: Mapping[str, str],
        tempo_limite_segundos: int,
    ) -> RespostaHttpBruta:
        del cabecalhos, tempo_limite_segundos
        fila = self._respostas.get(url)
        if not fila:
            raise ErroTransporteHttpRss(f"Sem resposta para '{url}'.", codigo_http=503)
        return fila.pop(0)


@final
class SimuladorEscalaFeeds:
    """Executa benchmark funcional controlado de 1 a 100 feeds RSS no orquestrador."""

    @classmethod
    def executar_simulacao_cem_feeds(
        cls,
        quantidade_feeds: int = 100,
    ) -> tuple[RelatorioSimulacaoEscala, tuple[dict[str, object], ...]]:
        """Simula `quantidade_feeds` feeds com sucesso 200, retry 429, 304, DLQ e idempotência."""
        n_dlq = 2 if quantidade_feeds >= 10 else 0
        n_304 = 3 if quantidade_feeds >= 10 else 0
        n_retry = 5 if quantidade_feeds >= 10 else 0
        n_direto = quantidade_feeds - n_dlq - n_304 - n_retry

        feeds: list[ConfiguracaoFeedRss] = []
        respostas_por_url: dict[str, list[RespostaHttpBruta]] = {}
        xml_por_feed: dict[str, str] = {}
        categoria_por_feed: dict[str, str] = {}

        for indice in range(quantidade_feeds):
            feed_id = f"g1_feed_{indice + 1:03d}"
            categoria = CATEGORIAS_SIMULACAO[indice % len(CATEGORIAS_SIMULACAO)]
            url = f"https://g1.globo.com/rss/simulado/{feed_id}/"
            feeds.append(
                ConfiguracaoFeedRss(
                    identificador=feed_id,
                    nome=f"G1 Simulado {indice + 1:03d}",
                    url=url,
                    habilitado=True,
                    categoria=categoria,
                    idioma="pt-BR",
                    intervalo_minutos=60,
                )
            )
            categoria_por_feed[feed_id] = categoria
            xml_feed = cls._construir_xml_feed(feed_id, categoria)
            xml_por_feed[feed_id] = xml_feed

            if indice < n_direto:
                fila = [RespostaHttpBruta(200, xml_feed, {"ETag": f'"{feed_id}-v1"'})]
                if indice == 0:
                    # 2ª entrega idêntica para provar idempotência do 1º feed
                    fila.append(
                        RespostaHttpBruta(200, xml_feed, {"ETag": f'"{feed_id}-v1"'})
                    )
                respostas_por_url[url] = fila
            elif indice < n_direto + n_retry:
                respostas_por_url[url] = [
                    RespostaHttpBruta(429, "Too Many Requests", {"Retry-After": "1"}),
                    RespostaHttpBruta(200, xml_feed, {"ETag": f'"{feed_id}-v1"'}),
                ]
            elif indice < n_direto + n_retry + n_304:
                respostas_por_url[url] = [
                    RespostaHttpBruta(304, "", {"ETag": f'"{feed_id}-v1"'}),
                ]
            else:
                respostas_por_url[url] = [
                    RespostaHttpBruta(503, "Service Unavailable", {}),
                    RespostaHttpBruta(503, "Service Unavailable", {}),
                    RespostaHttpBruta(503, "Service Unavailable", {}),
                ]

        config_rss = ConfiguracaoRss(
            fonte="g1",
            habilitado=True,
            intervalo_padrao_minutos=60,
            tempo_limite_segundos=15,
            maximo_tentativas=3,
            recuo_tentativa_segundos=1,
            fila_celery="enl.rss.ingestion",
            feeds=tuple(feeds),
            recuo_maximo_segundos=30,
            jitter_tentativa=True,
            limite_requisicoes_por_minuto=10_000,
            capacidade_maxima_feeds=max(100, quantidade_feeds),
        )
        transporte = _TransporteEscalaSimulado(respostas_por_url)
        limitador = LimitadorTaxaDominio(maximo_requisicoes_por_minuto=10_000)
        repositorio = RepositorioOperacionalMemoria()
        coletor = ColetorFeedRss(config_rss, transporte, limitador)
        orquestrador = OrquestradorIngestaoRss(
            configuracao_rss=config_rss,
            coletor_rss=coletor,
            repositorio_operacional=repositorio,
            gerador_jitter=lambda minimo, maximo: round((minimo + maximo) / 2.0, 2),
        )

        inicio = time.perf_counter()
        relatorio_lote = orquestrador.despachar_grupo_feeds_elegiveis()

        duplicadas_idempotencia = 0
        if quantidade_feeds > 0:
            res_idempotente = orquestrador.executar_tarefa_feed(feeds[0].identificador)
            duplicadas_idempotencia = res_idempotente.noticias_duplicadas

        duracao = max(time.perf_counter() - inicio, 0.0001)
        throughput = round(quantidade_feeds / duracao, 2)

        sucessos_200 = 0
        recuperados_retry = 0
        nao_mod_304 = 0
        dlq = 0
        noticias_inseridas = 0
        registros_bronze: list[dict[str, object]] = []
        instante_coleta = datetime(2026, 11, 28, 15, 1, 0, tzinfo=UTC)

        for resultado in relatorio_lote.resultados:
            if resultado.status == StatusExecucaoFeed.SUCESSO:
                sucessos_200 += 1
                noticias_inseridas += resultado.noticias_inseridas
                if resultado.tentativas_executadas > 1:
                    recuperados_retry += 1
                noticias_extraidas = AnalisadorXmlRss.extrair_noticias(
                    resultado.identificador_feed,
                    xml_por_feed[resultado.identificador_feed],
                )
                for noticia in noticias_extraidas:
                    registros_bronze.append(
                        {
                            "batch_id": "lote_escala_100",
                            "feed_id": noticia.identificador_feed,
                            "guid": noticia.guid or noticia.chave_deduplicacao,
                            "title": noticia.titulo,
                            "link": noticia.link,
                            "summary": noticia.resumo,
                            "categories": [
                                categoria_por_feed[resultado.identificador_feed]
                            ],
                            "published_at_utc": (
                                noticia.publicado_em_utc.isoformat()
                                if noticia.publicado_em_utc is not None
                                else instante_coleta.isoformat()
                            ),
                            "collected_at_utc": instante_coleta.isoformat(),
                            "dedup_hash": noticia.chave_deduplicacao,
                        }
                    )
            elif resultado.status == StatusExecucaoFeed.NAO_MODIFICADO_304:
                nao_mod_304 += 1
            elif resultado.status == StatusExecucaoFeed.ENVIADO_DLQ:
                dlq += 1

        relatorio = RelatorioSimulacaoEscala(
            total_feeds_configurados=relatorio_lote.total_feeds_configurados,
            total_feeds_elegiveis=relatorio_lote.total_feeds_elegiveis,
            feeds_sucesso_200=sucessos_200,
            feeds_recuperados_apos_retry=recuperados_retry,
            feeds_nao_modificados_304=nao_mod_304,
            feeds_encaminhados_dlq=dlq,
            total_noticias_unicas_inseridas=noticias_inseridas,
            total_duplicadas_idempotencia=duplicadas_idempotencia,
            duracao_segundos=round(duracao, 4),
            throughput_feeds_por_segundo=throughput,
        )
        return relatorio, tuple(registros_bronze)

    @staticmethod
    def _construir_xml_feed(feed_id: str, categoria: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<rss version="2.0"><channel>'
            f"<title>G1 {feed_id}</title>"
            "<link>https://g1.globo.com/</link>"
            f"<description>Feed simulado {feed_id}</description>"
            "<item>"
            f"<title>Notícia principal 1 de {categoria} no feed {feed_id}</title>"
            f"<link>https://g1.globo.com/{feed_id}/noticia-1.ghtml</link>"
            f"<guid>{feed_id}-guid-1</guid>"
            "<pubDate>Sat, 28 Nov 2026 15:00:00 +0000</pubDate>"
            f"<description>Resumo exclusivo RSS item 1 de {feed_id}.</description>"
            f"<category>{categoria}</category>"
            "</item>"
            "<item>"
            f"<title>Notícia principal 2 de {categoria} no feed {feed_id}</title>"
            f"<link>https://g1.globo.com/{feed_id}/noticia-2.ghtml</link>"
            f"<guid>{feed_id}-guid-2</guid>"
            "<pubDate>Sat, 28 Nov 2026 15:00:30 +0000</pubDate>"
            f"<description>Resumo exclusivo RSS item 2 de {feed_id}.</description>"
            f"<category>{categoria}</category>"
            "</item>"
            "</channel></rss>"
        )
