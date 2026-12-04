"""Pacote de governança OpenMetadata, linhagem, qualidade de dados e conformidade LGPD."""

from enterprise_news.governanca_catalogo.catalogo_openmetadata import (
    ArestaLinhagem,
    AtivoCatalogado,
    CatalogadorAtivosOpenMetadata,
    RelatorioSincronizacaoCatalogo,
)
from enterprise_news.governanca_catalogo.qualidade_lgpd import (
    AvaliadorGovernancaQualidadeLgpd,
    MetricasQualidadeGovernanca,
    RelatorioConformidadeLgpd,
)

__all__: list[str] = [
    "ArestaLinhagem",
    "AtivoCatalogado",
    "AvaliadorGovernancaQualidadeLgpd",
    "CatalogadorAtivosOpenMetadata",
    "MetricasQualidadeGovernanca",
    "RelatorioConformidadeLgpd",
    "RelatorioSincronizacaoCatalogo",
]
