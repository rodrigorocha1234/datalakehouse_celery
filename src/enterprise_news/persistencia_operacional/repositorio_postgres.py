"""Adaptador operacional PostgreSQL (DB-API 2.0 / psycopg) para o Enterprise News Lakehouse."""

import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, final, runtime_checkable

from enterprise_news.nucleo_dominio.excecoes_dominio import ErroPersistenciaOperacional
from enterprise_news.persistencia_operacional.modelos_operacionais import (
    StatusExecucaoFeed,
)


@final
@dataclass(frozen=True)
class ConfiguracaoConexaoPostgres:
    """Parâmetros de conexão ao PostgreSQL exclusivo `enl_postgres`."""

    host: str
    porta: int
    usuario: str
    senha: str
    banco: str

    @classmethod
    def carregar_do_ambiente(cls) -> "ConfiguracaoConexaoPostgres":
        """Carrega configuração a partir das variáveis `ENL_POSTGRES_*`."""
        return cls(
            host=os.getenv("ENL_POSTGRES_HOST", "127.0.0.1"),
            porta=int(os.getenv("ENL_POSTGRES_PORT", "5433")),
            usuario=os.getenv("ENL_POSTGRES_USER", "enl_postgres"),
            senha=os.getenv("ENL_POSTGRES_PASSWORD", "enl_postgres_dev"),
            banco=os.getenv("ENL_POSTGRES_DB", "enl_operacional"),
        )

    def gerar_dsn_libpq(self) -> str:
        """Gera string DSN no padrão libpq para conexão psycopg."""
        return (
            f"host={self.host} port={self.porta} dbname={self.banco} "
            f"user={self.usuario} password={self.senha}"
        )


@final
@dataclass(frozen=True)
class NoticiaRssColetada:
    """Registro de notícia coletada para persistência operacional no PostgreSQL."""

    identificador_feed: str
    guid_item: str
    titulo: str
    link: str
    resumo: str
    categorias: tuple[str, ...]
    publicado_em_utc: datetime | None
    coletado_em_utc: datetime
    hash_deduplicacao: str


@final
@dataclass(frozen=True)
class RegistroMensagemDlq:
    """Registro de mensagem encaminhada para DLQ no PostgreSQL operacional."""

    identificador_feed: str
    fila_origem: str
    fila_dlq: str
    exchange_dlx: str
    tentativas_executadas: int
    motivo_erro: str
    registrado_em_utc: datetime


@final
@dataclass(frozen=True)
class EstadoFeedPersistido:
    """Estado consolidado de execução e cache HTTP de um feed no PostgreSQL."""

    identificador_feed: str
    ultimo_status: StatusExecucaoFeed
    etag: str | None
    ultima_modificacao: str | None
    atualizado_em_utc: datetime


@runtime_checkable
class ProtocoloCursorDbApi(Protocol):
    """Contrato DB-API 2.0 mínimo de cursor SQL."""

    @property
    def rowcount(self) -> int:
        """Número de linhas afetadas pela última instrução."""
        ...

    def execute(self, consulta: str, parametros: Sequence[object] = ()) -> object:
        """Executa instrução SQL parametrizada."""
        ...

    def fetchone(self) -> Sequence[object] | None:
        """Retorna a próxima linha ou None."""
        ...

    def fetchall(self) -> Sequence[Sequence[object]]:
        """Retorna todas as linhas restantes."""
        ...


@runtime_checkable
class ProtocoloConexaoDbApi(Protocol):
    """Contrato DB-API 2.0 mínimo de conexão PostgreSQL."""

    def cursor(self) -> ProtocoloCursorDbApi:
        """Cria um cursor SQL."""
        ...

    def commit(self) -> None:
        """Confirma a transação corrente."""
        ...

    def close(self) -> None:
        """Fecha a conexão."""
        ...


DDL_POSTGRES_OPERACIONAL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS enl_pg_bloqueios_feed (
        identificador_feed TEXT PRIMARY KEY,
        expira_em_monotonico REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS enl_pg_controle_feeds (
        identificador_feed TEXT PRIMARY KEY,
        ultimo_status TEXT NOT NULL,
        etag TEXT,
        ultima_modificacao TEXT,
        atualizado_em_utc TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS enl_pg_noticias_dedup (
        identificador_feed TEXT NOT NULL,
        hash_deduplicacao TEXT NOT NULL,
        guid_item TEXT NOT NULL,
        titulo TEXT NOT NULL,
        link TEXT NOT NULL,
        coletado_em_utc TEXT NOT NULL,
        PRIMARY KEY (identificador_feed, hash_deduplicacao)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS enl_pg_registros_dlq (
        identificador_feed TEXT NOT NULL,
        fila_origem TEXT NOT NULL,
        fila_dlq TEXT NOT NULL,
        exchange_dlx TEXT NOT NULL,
        tentativas_executadas INTEGER NOT NULL,
        motivo_erro TEXT NOT NULL,
        registrado_em_utc TEXT NOT NULL
    )
    """,
)


@final
class RepositorioOperacionalPostgres:
    """Repositório operacional sobre DB-API 2.0 (`%s`) compatível com psycopg/PostgreSQL."""

    def __init__(
        self,
        conexao: ProtocoloConexaoDbApi,
        relogio_monotonico: Callable[[], float] = time.monotonic,
    ) -> None:
        self._conexao = conexao
        self._relogio = relogio_monotonico
        self._inicializar_esquema()

    @classmethod
    def conectar_psycopg(
        cls,
        config: ConfiguracaoConexaoPostgres,
        fabrica_conexao: Callable[[str], ProtocoloConexaoDbApi] | None = None,
    ) -> "RepositorioOperacionalPostgres":
        """Abre conexão usando `fabrica_conexao` injetada ou driver `psycopg`."""
        dsn = config.gerar_dsn_libpq()
        if fabrica_conexao is not None:
            return cls(fabrica_conexao(dsn))
        raise ErroPersistenciaOperacional(
            "Forneça fabrica_conexao ou instale o driver psycopg para conectar ao PostgreSQL."
        )

    def _inicializar_esquema(self) -> None:
        cursor = self._conexao.cursor()
        for instrucao in DDL_POSTGRES_OPERACIONAL:
            cursor.execute(instrucao)
        self._conexao.commit()

    def adquirir_bloqueio_feed(
        self,
        identificador_feed: str,
        duracao_segundos: int,
    ) -> bool:
        """Adquire lock exclusivo por feed respeitando TTL em segundos."""
        agora = self._relogio()
        cursor = self._conexao.cursor()
        cursor.execute(
            "SELECT expira_em_monotonico FROM enl_pg_bloqueios_feed WHERE identificador_feed = %s",
            (identificador_feed,),
        )
        linha = cursor.fetchone()
        if linha is not None and float(str(linha[0])) > agora:
            return False

        novo_limite = agora + float(duracao_segundos)
        cursor.execute(
            """
            INSERT INTO enl_pg_bloqueios_feed (identificador_feed, expira_em_monotonico)
            VALUES (%s, %s)
            ON CONFLICT(identificador_feed) DO UPDATE SET
                expira_em_monotonico = excluded.expira_em_monotonico
            """,
            (identificador_feed, novo_limite),
        )
        self._conexao.commit()
        return True

    def liberar_bloqueio_feed(self, identificador_feed: str) -> None:
        """Remove o lock ativo do feed."""
        cursor = self._conexao.cursor()
        cursor.execute(
            "DELETE FROM enl_pg_bloqueios_feed WHERE identificador_feed = %s",
            (identificador_feed,),
        )
        self._conexao.commit()

    def registrar_sucesso_coleta(
        self,
        *,
        identificador_feed: str,
        noticias_novas: tuple[NoticiaRssColetada, ...],
        duplicadas_intra_feed: int,
        novo_etag: str | None,
        nova_ultima_modificacao: str | None,
        instante_utc: datetime,
    ) -> tuple[int, int]:
        """Registra notícias deduplicadas e atualiza o estado de sucesso do feed."""
        cursor = self._conexao.cursor()
        inseridas = 0
        duplicadas = duplicadas_intra_feed

        for noticia in noticias_novas:
            cursor.execute(
                """
                SELECT 1 FROM enl_pg_noticias_dedup
                WHERE identificador_feed = %s AND hash_deduplicacao = %s
                """,
                (identificador_feed, noticia.hash_deduplicacao),
            )
            if cursor.fetchone() is not None:
                duplicadas += 1
                continue

            cursor.execute(
                """
                INSERT INTO enl_pg_noticias_dedup (
                    identificador_feed,
                    hash_deduplicacao,
                    guid_item,
                    titulo,
                    link,
                    coletado_em_utc
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    identificador_feed,
                    noticia.hash_deduplicacao,
                    noticia.guid_item,
                    noticia.titulo,
                    noticia.link,
                    noticia.coletado_em_utc.isoformat(),
                ),
            )
            inseridas += 1

        cursor.execute(
            """
            INSERT INTO enl_pg_controle_feeds (
                identificador_feed,
                ultimo_status,
                etag,
                ultima_modificacao,
                atualizado_em_utc
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT(identificador_feed) DO UPDATE SET
                ultimo_status = excluded.ultimo_status,
                etag = excluded.etag,
                ultima_modificacao = excluded.ultima_modificacao,
                atualizado_em_utc = excluded.atualizado_em_utc
            """,
            (
                identificador_feed,
                StatusExecucaoFeed.SUCESSO.value,
                novo_etag,
                nova_ultima_modificacao,
                instante_utc.isoformat(),
            ),
        )
        self._conexao.commit()
        return inseridas, duplicadas

    def obter_estado_feed(self, identificador_feed: str) -> EstadoFeedPersistido:
        """Retorna o estado persistido do feed ou lança ErroPersistenciaOperacional."""
        cursor = self._conexao.cursor()
        cursor.execute(
            """
            SELECT identificador_feed, ultimo_status, etag, ultima_modificacao, atualizado_em_utc
            FROM enl_pg_controle_feeds
            WHERE identificador_feed = %s
            """,
            (identificador_feed,),
        )
        linha = cursor.fetchone()
        if linha is None:
            raise ErroPersistenciaOperacional(
                f"Estado do feed '{identificador_feed}' não encontrado no PostgreSQL."
            )
        return EstadoFeedPersistido(
            identificador_feed=str(linha[0]),
            ultimo_status=StatusExecucaoFeed(str(linha[1])),
            etag=str(linha[2]) if linha[2] is not None else None,
            ultima_modificacao=str(linha[3]) if linha[3] is not None else None,
            atualizado_em_utc=datetime.fromisoformat(str(linha[4])),
        )

    def registrar_envio_dlq(self, registro: RegistroMensagemDlq) -> None:
        """Persiste registro de mensagem enviada à DLQ no PostgreSQL."""
        cursor = self._conexao.cursor()
        cursor.execute(
            """
            INSERT INTO enl_pg_registros_dlq (
                identificador_feed,
                fila_origem,
                fila_dlq,
                exchange_dlx,
                tentativas_executadas,
                motivo_erro,
                registrado_em_utc
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                registro.identificador_feed,
                registro.fila_origem,
                registro.fila_dlq,
                registro.exchange_dlx,
                registro.tentativas_executadas,
                registro.motivo_erro,
                registro.registrado_em_utc.isoformat(),
            ),
        )
        self._conexao.commit()

    def listar_registros_dlq(self) -> tuple[RegistroMensagemDlq, ...]:
        """Lista todos os registros encaminhados à DLQ."""
        cursor = self._conexao.cursor()
        cursor.execute(
            """
            SELECT
                identificador_feed,
                fila_origem,
                fila_dlq,
                exchange_dlx,
                tentativas_executadas,
                motivo_erro,
                registrado_em_utc
            FROM enl_pg_registros_dlq
            """
        )
        return tuple(
            RegistroMensagemDlq(
                identificador_feed=str(linha[0]),
                fila_origem=str(linha[1]),
                fila_dlq=str(linha[2]),
                exchange_dlx=str(linha[3]),
                tentativas_executadas=int(str(linha[4])),
                motivo_erro=str(linha[5]),
                registrado_em_utc=datetime.fromisoformat(str(linha[6])),
            )
            for linha in cursor.fetchall()
        )
