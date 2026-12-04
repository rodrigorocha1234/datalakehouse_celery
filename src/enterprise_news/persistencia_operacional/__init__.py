"""Pacote de persistência operacional para ingestão RSS e controle de estado."""

from enterprise_news.persistencia_operacional.modelos_operacionais import (
    EstadoHttpFeed,
    NoticiaRssExtraida,
    RegistroDlqFeed,
    RegistroExecucaoFeed,
    RepositorioOperacionalProtocolo,
    StatusExecucaoFeed,
    obter_utc_agora,
)
from enterprise_news.persistencia_operacional.repositorio_memoria import (
    RepositorioOperacionalMemoria,
)
from enterprise_news.persistencia_operacional.repositorio_sql import (
    RepositorioOperacionalSql,
)

__all__: list[str] = [
    "EstadoHttpFeed",
    "NoticiaRssExtraida",
    "RegistroDlqFeed",
    "RegistroExecucaoFeed",
    "RepositorioOperacionalMemoria",
    "RepositorioOperacionalProtocolo",
    "RepositorioOperacionalSql",
    "StatusExecucaoFeed",
    "obter_utc_agora",
]
