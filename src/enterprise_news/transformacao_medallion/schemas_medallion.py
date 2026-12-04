"""Schemas explícitos e fortemente tipados das camadas Silver e Gold (Medallion)."""

from dataclasses import dataclass
from datetime import datetime
from typing import final


@final
@dataclass(frozen=True)
class NoticiaSilver:
    """Registro limpo, tipado, deduplicado e normalizado na Camada Silver."""

    dedup_hash: str
    batch_id: str
    feed_id: str
    guid: str
    title: str
    canonical_url: str
    summary: str
    primary_category: str
    language_code: str
    published_at_utc: datetime
    collected_at_utc: datetime
    processed_at_utc: datetime


@final
@dataclass(frozen=True)
class RegistroQuarentenaSilver:
    """Registro rejeitado pelas regras Silver com motivo auditável de quarentena."""

    batch_id: str
    feed_id: str
    dedup_hash: str
    motivo_rejeicao: str
    registro_bruto_json: str
    quarentenado_em_utc: datetime


@final
@dataclass(frozen=True)
class DimensaoFonte:
    """Dimensão Gold `dim_source`."""

    source_key: str
    feed_id: str
    source_name: str


@final
@dataclass(frozen=True)
class DimensaoData:
    """Dimensão Gold `dim_date` (UTC)."""

    date_key: int
    data_iso: str
    ano: int
    mes: int
    dia: int


@final
@dataclass(frozen=True)
class DimensaoCategoria:
    """Dimensão Gold `dim_category`."""

    category_key: str
    category_name: str


@final
@dataclass(frozen=True)
class DimensaoIdioma:
    """Dimensão Gold `dim_language`."""

    language_key: str
    language_code: str


@final
@dataclass(frozen=True)
class FatoNoticia:
    """Fato Gold `fact_news`."""

    news_key: str
    dedup_hash: str
    source_key: str
    date_key: int
    category_key: str
    language_key: str
    batch_id: str
    published_at_utc: datetime
    collected_at_utc: datetime
    latencia_ingestao_segundos: float


@final
@dataclass(frozen=True)
class FatoExecucaoFeed:
    """Fato Gold `fact_feed_execution`."""

    batch_id: str
    registros_lidos: int
    registros_aceitos: int
    registros_deduplicados: int
    registros_quarentenados: int
    processado_em_utc: datetime


@final
@dataclass(frozen=True)
class FatoQualidadeDados:
    """Fato Gold `fact_data_quality`."""

    batch_id: str
    total_avaliados: int
    total_aprovados: int
    taxa_aprovacao: float
    aprovado: bool
    avaliado_em_utc: datetime


@final
@dataclass(frozen=True)
class MartVolumeDiario:
    """Data Mart Gold `mart_volume_diario`."""

    date_key: int
    data_iso: str
    total_news: int


@final
@dataclass(frozen=True)
class MartDesempenhoFontes:
    """Data Mart Gold `mart_desempenho_fontes`."""

    feed_id: str
    total_news: int
    taxa_duplicacao: float


@final
@dataclass(frozen=True)
class MartDistribuicaoCategorias:
    """Data Mart Gold `mart_distribuicao_categorias`."""

    category_name: str
    total_news: int
    participacao_percentual: float


@final
@dataclass(frozen=True)
class MartFrescorIngestao:
    """Data Mart Gold `mart_frescor_ingestao`."""

    feed_id: str
    ultima_coleta_utc: datetime
    latencia_media_segundos: float


@final
@dataclass(frozen=True)
class MartQualidadeDados:
    """Data Mart Gold `mart_qualidade_dados`."""

    batch_id: str
    taxa_aprovacao: float
    registros_quarentenados: int
    aprovado: bool
