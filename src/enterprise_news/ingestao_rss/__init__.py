"""Pacote de ingestão RSS: transporte HTTP, rate limit, parser XML e coletor."""

from enterprise_news.ingestao_rss.analisador_xml import AnalisadorXmlRss
from enterprise_news.ingestao_rss.coletor_feed import (
    ColetorFeedRss,
    ResultadoColetaFeed,
)
from enterprise_news.ingestao_rss.limitador_taxa import LimitadorTaxaDominio
from enterprise_news.ingestao_rss.transporte_http import (
    RespostaHttpBruta,
    TransporteHttpProtocolo,
    TransporteHttpRequests,
)

__all__: list[str] = [
    "AnalisadorXmlRss",
    "ColetorFeedRss",
    "LimitadorTaxaDominio",
    "RespostaHttpBruta",
    "ResultadoColetaFeed",
    "TransporteHttpProtocolo",
    "TransporteHttpRequests",
]
