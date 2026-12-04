"""Pacote de transformações Medallion Bronze → Silver → Gold e qualidade de dados."""

from enterprise_news.transformacao_medallion.qualidade_expectativas import (
    AvaliadorQualidadeExpectativas,
    RelatorioQualidadeLote,
    ResultadoExpectativa,
)
from enterprise_news.transformacao_medallion.schemas_medallion import (
    DimensaoCategoria,
    DimensaoData,
    DimensaoFonte,
    DimensaoIdioma,
    FatoExecucaoFeed,
    FatoNoticia,
    FatoQualidadeDados,
    MartDesempenhoFontes,
    MartDistribuicaoCategorias,
    MartFrescorIngestao,
    MartQualidadeDados,
    MartVolumeDiario,
    NoticiaSilver,
    RegistroQuarentenaSilver,
)
from enterprise_news.transformacao_medallion.transformador_gold import (
    ResultadoTransformacaoGold,
    TransformadorSilverGold,
)
from enterprise_news.transformacao_medallion.transformador_silver import (
    ResultadoTransformacaoSilver,
    TransformadorBronzeSilver,
    limpar_texto_editorial,
    normalizar_url_canonica,
)

RegistroNoticiaSilver = NoticiaSilver

__all__: list[str] = [
    "AvaliadorQualidadeExpectativas",
    "DimensaoCategoria",
    "DimensaoData",
    "DimensaoFonte",
    "DimensaoIdioma",
    "FatoExecucaoFeed",
    "FatoNoticia",
    "FatoQualidadeDados",
    "MartDesempenhoFontes",
    "MartDistribuicaoCategorias",
    "MartFrescorIngestao",
    "MartQualidadeDados",
    "MartVolumeDiario",
    "NoticiaSilver",
    "RegistroNoticiaSilver",
    "RegistroQuarentenaSilver",
    "RelatorioQualidadeLote",
    "ResultadoExpectativa",
    "ResultadoTransformacaoGold",
    "ResultadoTransformacaoSilver",
    "TransformadorBronzeSilver",
    "TransformadorSilverGold",
    "limpar_texto_editorial",
    "normalizar_url_canonica",
]
