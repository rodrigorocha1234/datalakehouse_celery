"""Coletor de feeds RSS com conditional GET, rate limit por domínio e parser XML."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import final
from urllib.parse import urlparse

from enterprise_news.gestao_configuracao.configuracao_rss import (
    ConfiguracaoFeedRss,
    ConfiguracaoRss,
)
from enterprise_news.ingestao_rss.analisador_xml import AnalisadorXmlRss
from enterprise_news.ingestao_rss.limitador_taxa import LimitadorTaxaDominio
from enterprise_news.ingestao_rss.transporte_http import TransporteHttpProtocolo
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroTransporteHttpRss
from enterprise_news.persistencia_operacional.modelos_operacionais import (
    EstadoHttpFeed,
    NoticiaRssExtraida,
)


@final
@dataclass(frozen=True)
class ResultadoColetaFeed:
    """Resultado estruturado da coleta HTTP e análise XML de um feed RSS."""

    identificador_feed: str
    codigo_http: int
    nao_modificado: bool
    noticias: tuple[NoticiaRssExtraida, ...]
    etag: str | None
    ultimo_modificado: str | None


@final
class ColetorFeedRss:
    """Executa coleta condicional de um feed RSS respeitando rate limit e timeout."""

    def __init__(
        self,
        configuracao_rss: ConfiguracaoRss,
        transporte_http: TransporteHttpProtocolo,
        limitador_taxa: LimitadorTaxaDominio | None = None,
    ) -> None:
        self._configuracao_rss = configuracao_rss
        self._transporte_http = transporte_http
        self._limitador_taxa = (
            limitador_taxa
            if limitador_taxa is not None
            else LimitadorTaxaDominio(
                maximo_requisicoes_por_minuto=configuracao_rss.limite_requisicoes_por_minuto
            )
        )

    def coletar_feed(
        self,
        feed: ConfiguracaoFeedRss,
        estado_anterior: EstadoHttpFeed | None = None,
    ) -> ResultadoColetaFeed:
        """Realiza conditional GET (ETag/Last-Modified) e extrai itens do feed RSS."""
        dominio = urlparse(feed.url).netloc
        self._limitador_taxa.registrar_acesso(dominio)

        cabecalhos: dict[str, str] = {
            "User-Agent": self._configuracao_rss.agente_usuario,
            "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.1",
        }
        if estado_anterior is not None:
            if estado_anterior.etag:
                cabecalhos["If-None-Match"] = estado_anterior.etag
            if estado_anterior.ultimo_modificado:
                cabecalhos["If-Modified-Since"] = estado_anterior.ultimo_modificado

        resposta = self._transporte_http.buscar_recurso(
            url=feed.url,
            cabecalhos=cabecalhos,
            tempo_limite_segundos=self._configuracao_rss.tempo_limite_segundos,
        )

        etag_resposta = self._buscar_cabecalho(resposta.cabecalhos, "ETag")
        ultimo_modificado_resposta = self._buscar_cabecalho(
            resposta.cabecalhos, "Last-Modified"
        )

        if resposta.codigo_status == 304:
            return ResultadoColetaFeed(
                identificador_feed=feed.identificador,
                codigo_http=304,
                nao_modificado=True,
                noticias=(),
                etag=etag_resposta
                or (estado_anterior.etag if estado_anterior is not None else None),
                ultimo_modificado=ultimo_modificado_resposta
                or (
                    estado_anterior.ultimo_modificado
                    if estado_anterior is not None
                    else None
                ),
            )

        if resposta.codigo_status == 429:
            retry_after = self._interpretar_retry_after(
                self._buscar_cabecalho(resposta.cabecalhos, "Retry-After")
            )
            raise ErroTransporteHttpRss(
                f"Rate limit HTTP 429 recebido para o feed '{feed.identificador}'.",
                codigo_http=429,
                tentar_novamente_apos_segundos=retry_after,
            )

        if resposta.codigo_status >= 400 or resposta.codigo_status < 200:
            raise ErroTransporteHttpRss(
                f"Resposta HTTP inesperada ({resposta.codigo_status}) para o feed "
                f"'{feed.identificador}'.",
                codigo_http=resposta.codigo_status,
            )

        noticias = AnalisadorXmlRss.extrair_noticias(
            identificador_feed=feed.identificador,
            conteudo_xml=resposta.corpo_texto,
        )
        return ResultadoColetaFeed(
            identificador_feed=feed.identificador,
            codigo_http=resposta.codigo_status,
            nao_modificado=False,
            noticias=noticias,
            etag=etag_resposta,
            ultimo_modificado=ultimo_modificado_resposta,
        )

    @staticmethod
    def _buscar_cabecalho(cabecalhos: Mapping[str, str], nome: str) -> str | None:
        alvo = nome.lower()
        for chave, valor in cabecalhos.items():
            if chave.lower() == alvo and valor.strip():
                return valor.strip()
        return None

    @staticmethod
    def _interpretar_retry_after(valor: str | None) -> float | None:
        if valor is None:
            return None
        try:
            segundos = float(valor)
            return segundos if segundos > 0 else None
        except ValueError:
            return None
