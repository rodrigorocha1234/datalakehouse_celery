"""Modelos e protocolos da camada de persistência operacional de ingestão RSS."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol, final, runtime_checkable


def obter_utc_agora() -> datetime:
    """Retorna o timestamp atual em UTC com informação de fuso horário."""
    return datetime.now(UTC)


class StatusExecucaoFeed(StrEnum):
    """Estados operacionais de uma execução de tarefa de feed RSS."""

    SUCESSO = "sucesso"
    NAO_MODIFICADO_304 = "nao_modificado_304"
    FALHA_TRANSITORIA = "falha_transitoria"
    ENVIADO_DLQ = "enviado_dlq"
    BLOQUEADO_CONCORRENCIA = "bloqueado_concorrencia"


@final
@dataclass(frozen=True)
class NoticiaRssExtraida:
    """Representação tipada de um item extraído exclusivamente do XML RSS."""

    identificador_feed: str
    chave_deduplicacao: str
    guid: str | None
    titulo: str
    link: str
    resumo: str
    categoria: str
    publicado_em_utc: datetime | None
    coletado_em_utc: datetime = field(default_factory=obter_utc_agora)


@final
@dataclass(frozen=True)
class EstadoHttpFeed:
    """Estado de cache condicional (ETag / Last-Modified) por feed RSS."""

    identificador_feed: str
    etag: str | None
    ultimo_modificado: str | None
    atualizado_em_utc: datetime = field(default_factory=obter_utc_agora)


@final
@dataclass(frozen=True)
class RegistroDlqFeed:
    """Registro de evento encaminhado para Dead Letter Queue (enl.ops.dlq)."""

    identificador_feed: str
    fila_dlq: str
    exchange_dlx: str
    motivo: str
    tentativas_executadas: int
    codigo_http: int | None
    registrado_em_utc: datetime = field(default_factory=obter_utc_agora)


@final
@dataclass(frozen=True)
class RegistroExecucaoFeed:
    """Resumo auditável da execução de uma tarefa individual de ingestão de feed."""

    identificador_feed: str
    status: StatusExecucaoFeed
    codigo_http: int | None
    noticias_inseridas: int
    noticias_duplicadas: int
    tentativas_executadas: int
    atrasos_retentativa_segundos: tuple[float, ...]
    encaminhado_dlq: bool
    mensagem_erro: str | None = None
    executado_em_utc: datetime = field(default_factory=obter_utc_agora)


@runtime_checkable
class RepositorioOperacionalProtocolo(Protocol):
    """Contrato de persistência operacional para estado HTTP, locks, deduplicação e DLQ."""

    def obter_estado_http(self, identificador_feed: str) -> EstadoHttpFeed | None:
        """Retorna o estado condicional HTTP salvo para o feed, se existir."""
        ...

    def salvar_estado_http(self, estado: EstadoHttpFeed) -> None:
        """Persiste ou atualiza ETag e Last-Modified de um feed."""
        ...

    def adquirir_bloqueio_feed(
        self,
        identificador_feed: str,
        duracao_segundos: int,
    ) -> bool:
        """Adquire lock exclusivo por feed; retorna False se já houver lock ativo."""
        ...

    def liberar_bloqueio_feed(self, identificador_feed: str) -> None:
        """Libera o lock exclusivo do feed após o término da tarefa."""
        ...

    def registrar_noticias(
        self,
        identificador_feed: str,
        noticias: tuple[NoticiaRssExtraida, ...],
    ) -> tuple[int, int]:
        """Registra notícias deduplicadas e retorna `(inseridas, duplicadas)`."""
        ...

    def registrar_execucao(self, registro: RegistroExecucaoFeed) -> None:
        """Armazena o histórico auditável de uma execução de feed."""
        ...

    def registrar_dlq(self, registro: RegistroDlqFeed) -> None:
        """Registra um evento de falha exaurida encaminhado à DLQ."""
        ...

    def listar_registros_dlq(self) -> tuple[RegistroDlqFeed, ...]:
        """Lista todos os registros encaminhados à DLQ."""
        ...

    def listar_execucoes(self) -> tuple[RegistroExecucaoFeed, ...]:
        """Lista todas as execuções registradas no repositório operacional."""
        ...
