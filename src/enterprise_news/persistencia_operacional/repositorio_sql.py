"""Repositório operacional SQL (SQLite local/memória com DDL compatível com PostgreSQL)."""

import json
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime
from typing import final

from enterprise_news.nucleo_dominio.excecoes_dominio import ErroPersistenciaOperacional
from enterprise_news.persistencia_operacional.modelos_operacionais import (
    EstadoHttpFeed,
    NoticiaRssExtraida,
    RegistroDlqFeed,
    RegistroExecucaoFeed,
    StatusExecucaoFeed,
)

DDL_TABELAS_OPERACIONAIS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS enl_estado_http_feed (
        identificador_feed TEXT PRIMARY KEY,
        etag TEXT,
        ultimo_modificado TEXT,
        atualizado_em_utc TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS enl_bloqueio_feed (
        identificador_feed TEXT PRIMARY KEY,
        expira_em_monotonico REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS enl_noticias_deduplicacao (
        identificador_feed TEXT NOT NULL,
        chave_deduplicacao TEXT NOT NULL,
        guid TEXT,
        titulo TEXT NOT NULL,
        link TEXT NOT NULL,
        publicado_em_utc TEXT,
        coletado_em_utc TEXT NOT NULL,
        PRIMARY KEY (identificador_feed, chave_deduplicacao)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS enl_execucoes_feed (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        identificador_feed TEXT NOT NULL,
        status TEXT NOT NULL,
        codigo_http INTEGER,
        noticias_inseridas INTEGER NOT NULL,
        noticias_duplicadas INTEGER NOT NULL,
        tentativas_executadas INTEGER NOT NULL,
        atrasos_json TEXT NOT NULL,
        encaminhado_dlq INTEGER NOT NULL,
        mensagem_erro TEXT,
        executado_em_utc TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS enl_registros_dlq (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        identificador_feed TEXT NOT NULL,
        fila_dlq TEXT NOT NULL,
        exchange_dlx TEXT NOT NULL,
        motivo TEXT NOT NULL,
        tentativas_executadas INTEGER NOT NULL,
        codigo_http INTEGER,
        registrado_em_utc TEXT NOT NULL
    )
    """,
)


@final
class RepositorioOperacionalSql:
    """Persistência operacional em banco relacional para controle de ingestão RSS."""

    def __init__(
        self,
        caminho_banco: str,
        relogio_monotonico: Callable[[], float] = time.monotonic,
    ) -> None:
        self._caminho_banco = caminho_banco
        self._relogio = relogio_monotonico
        try:
            self._conexao = sqlite3.connect(caminho_banco)
            self._inicializar_esquema()
        except sqlite3.Error as erro:
            raise ErroPersistenciaOperacional(
                f"Falha ao inicializar repositório operacional SQL em '{caminho_banco}'."
            ) from erro

    def _inicializar_esquema(self) -> None:
        with self._conexao:
            for instrucao in DDL_TABELAS_OPERACIONAIS:
                self._conexao.execute(instrucao)

    def fechar(self) -> None:
        """Fecha a conexão SQL aberta pelo repositório."""
        self._conexao.close()

    def obter_estado_http(self, identificador_feed: str) -> EstadoHttpFeed | None:
        """Consulta ETag e Last-Modified persistidos para o feed."""
        cursor = self._conexao.execute(
            """
            SELECT identificador_feed, etag, ultimo_modificado, atualizado_em_utc
            FROM enl_estado_http_feed
            WHERE identificador_feed = ?
            """,
            (identificador_feed,),
        )
        linha = cursor.fetchone()
        if linha is None:
            return None
        return EstadoHttpFeed(
            identificador_feed=str(linha[0]),
            etag=str(linha[1]) if linha[1] is not None else None,
            ultimo_modificado=str(linha[2]) if linha[2] is not None else None,
            atualizado_em_utc=datetime.fromisoformat(str(linha[3])),
        )

    def salvar_estado_http(self, estado: EstadoHttpFeed) -> None:
        """Insere ou atualiza ETag e Last-Modified do feed."""
        with self._conexao:
            self._conexao.execute(
                """
                INSERT INTO enl_estado_http_feed (
                    identificador_feed, etag, ultimo_modificado, atualizado_em_utc
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT(identificador_feed) DO UPDATE SET
                    etag = excluded.etag,
                    ultimo_modificado = excluded.ultimo_modificado,
                    atualizado_em_utc = excluded.atualizado_em_utc
                """,
                (
                    estado.identificador_feed,
                    estado.etag,
                    estado.ultimo_modificado,
                    estado.atualizado_em_utc.isoformat(),
                ),
            )

    def adquirir_bloqueio_feed(
        self,
        identificador_feed: str,
        duracao_segundos: int,
    ) -> bool:
        """Adquire lock transacional por feed respeitando TTL em segundos."""
        agora = self._relogio()
        novo_limite = agora + float(duracao_segundos)
        with self._conexao:
            cursor = self._conexao.execute(
                """
                SELECT expira_em_monotonico
                FROM enl_bloqueio_feed
                WHERE identificador_feed = ?
                """,
                (identificador_feed,),
            )
            linha = cursor.fetchone()
            if linha is not None and float(linha[0]) > agora:
                return False

            self._conexao.execute(
                """
                INSERT INTO enl_bloqueio_feed (identificador_feed, expira_em_monotonico)
                VALUES (?, ?)
                ON CONFLICT(identificador_feed) DO UPDATE SET
                    expira_em_monotonico = excluded.expira_em_monotonico
                """,
                (identificador_feed, novo_limite),
            )
        return True

    def liberar_bloqueio_feed(self, identificador_feed: str) -> None:
        """Remove o lock ativo do feed após término da execução."""
        with self._conexao:
            self._conexao.execute(
                "DELETE FROM enl_bloqueio_feed WHERE identificador_feed = ?",
                (identificador_feed,),
            )

    def registrar_noticias(
        self,
        identificador_feed: str,
        noticias: tuple[NoticiaRssExtraida, ...],
    ) -> tuple[int, int]:
        """Persiste chaves de deduplicação e contabiliza inseridas vs. duplicadas."""
        inseridas = 0
        duplicadas = 0
        with self._conexao:
            for noticia in noticias:
                cursor = self._conexao.execute(
                    """
                    INSERT OR IGNORE INTO enl_noticias_deduplicacao (
                        identificador_feed,
                        chave_deduplicacao,
                        guid,
                        titulo,
                        link,
                        publicado_em_utc,
                        coletado_em_utc
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        identificador_feed,
                        noticia.chave_deduplicacao,
                        noticia.guid,
                        noticia.titulo,
                        noticia.link,
                        noticia.publicado_em_utc.isoformat()
                        if noticia.publicado_em_utc is not None
                        else None,
                        noticia.coletado_em_utc.isoformat(),
                    ),
                )
                if cursor.rowcount == 1:
                    inseridas += 1
                else:
                    duplicadas += 1
        return inseridas, duplicadas

    def registrar_execucao(self, registro: RegistroExecucaoFeed) -> None:
        """Persiste o resumo auditável de execução da tarefa de ingestão."""
        with self._conexao:
            self._conexao.execute(
                """
                INSERT INTO enl_execucoes_feed (
                    identificador_feed,
                    status,
                    codigo_http,
                    noticias_inseridas,
                    noticias_duplicadas,
                    tentativas_executadas,
                    atrasos_json,
                    encaminhado_dlq,
                    mensagem_erro,
                    executado_em_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    registro.identificador_feed,
                    registro.status.value,
                    registro.codigo_http,
                    registro.noticias_inseridas,
                    registro.noticias_duplicadas,
                    registro.tentativas_executadas,
                    json.dumps(list(registro.atrasos_retentativa_segundos)),
                    1 if registro.encaminhado_dlq else 0,
                    registro.mensagem_erro,
                    registro.executado_em_utc.isoformat(),
                ),
            )

    def registrar_dlq(self, registro: RegistroDlqFeed) -> None:
        """Persiste o registro de encaminhamento de falha exaurida à DLQ."""
        with self._conexao:
            self._conexao.execute(
                """
                INSERT INTO enl_registros_dlq (
                    identificador_feed,
                    fila_dlq,
                    exchange_dlx,
                    motivo,
                    tentativas_executadas,
                    codigo_http,
                    registrado_em_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    registro.identificador_feed,
                    registro.fila_dlq,
                    registro.exchange_dlx,
                    registro.motivo,
                    registro.tentativas_executadas,
                    registro.codigo_http,
                    registro.registrado_em_utc.isoformat(),
                ),
            )

    def listar_registros_dlq(self) -> tuple[RegistroDlqFeed, ...]:
        """Lista todos os registros encaminhados à DLQ ordenados por inserção."""
        cursor = self._conexao.execute(
            """
            SELECT
                identificador_feed,
                fila_dlq,
                exchange_dlx,
                motivo,
                tentativas_executadas,
                codigo_http,
                registrado_em_utc
            FROM enl_registros_dlq
            ORDER BY id ASC
            """
        )
        registros: list[RegistroDlqFeed] = []
        for linha in cursor.fetchall():
            registros.append(
                RegistroDlqFeed(
                    identificador_feed=str(linha[0]),
                    fila_dlq=str(linha[1]),
                    exchange_dlx=str(linha[2]),
                    motivo=str(linha[3]),
                    tentativas_executadas=int(linha[4]),
                    codigo_http=int(linha[5]) if linha[5] is not None else None,
                    registrado_em_utc=datetime.fromisoformat(str(linha[6])),
                )
            )
        return tuple(registros)

    def listar_execucoes(self) -> tuple[RegistroExecucaoFeed, ...]:
        """Lista todas as execuções persistidas em ordem cronológica."""
        cursor = self._conexao.execute(
            """
            SELECT
                identificador_feed,
                status,
                codigo_http,
                noticias_inseridas,
                noticias_duplicadas,
                tentativas_executadas,
                atrasos_json,
                encaminhado_dlq,
                mensagem_erro,
                executado_em_utc
            FROM enl_execucoes_feed
            ORDER BY id ASC
            """
        )
        execucoes: list[RegistroExecucaoFeed] = []
        for linha in cursor.fetchall():
            atrasos_brutos: object = json.loads(str(linha[6]))
            atrasos: tuple[float, ...] = ()
            if isinstance(atrasos_brutos, list):
                atrasos = tuple(
                    float(item)
                    for item in atrasos_brutos
                    if isinstance(item, (int, float))
                )
            execucoes.append(
                RegistroExecucaoFeed(
                    identificador_feed=str(linha[0]),
                    status=StatusExecucaoFeed(str(linha[1])),
                    codigo_http=int(linha[2]) if linha[2] is not None else None,
                    noticias_inseridas=int(linha[3]),
                    noticias_duplicadas=int(linha[4]),
                    tentativas_executadas=int(linha[5]),
                    atrasos_retentativa_segundos=atrasos,
                    encaminhado_dlq=bool(linha[7]),
                    mensagem_erro=str(linha[8]) if linha[8] is not None else None,
                    executado_em_utc=datetime.fromisoformat(str(linha[9])),
                )
            )
        return tuple(execucoes)
