"""Repositório SQL de checkpoints de lotes Bronze com máquina de estados estrita."""

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, final

from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroPersistenciaOperacional,
    ErroTransicaoCheckpoint,
)
from enterprise_news.persistencia_operacional.modelos_operacionais import obter_utc_agora


class EstadoCheckpointLote(StrEnum):
    """Estados operacionais do ciclo de vida de um lote na Camada Bronze."""

    INICIADO = "iniciado"
    PAYLOAD_GRAVADO = "payload_gravado"
    FALHA_PARCIAL = "falha_parcial"
    EM_REPLAY = "em_replay"
    CONCLUIDO = "concluido"
    QUARENTENA = "quarentena"


TRANSICOES_PERMITIDAS: Final[dict[EstadoCheckpointLote, frozenset[EstadoCheckpointLote]]] = {
    EstadoCheckpointLote.INICIADO: frozenset(
        {
            EstadoCheckpointLote.PAYLOAD_GRAVADO,
            EstadoCheckpointLote.FALHA_PARCIAL,
            EstadoCheckpointLote.QUARENTENA,
        }
    ),
    EstadoCheckpointLote.PAYLOAD_GRAVADO: frozenset(
        {
            EstadoCheckpointLote.CONCLUIDO,
            EstadoCheckpointLote.FALHA_PARCIAL,
            EstadoCheckpointLote.QUARENTENA,
        }
    ),
    EstadoCheckpointLote.FALHA_PARCIAL: frozenset(
        {
            EstadoCheckpointLote.EM_REPLAY,
            EstadoCheckpointLote.CONCLUIDO,
            EstadoCheckpointLote.QUARENTENA,
        }
    ),
    EstadoCheckpointLote.EM_REPLAY: frozenset(
        {
            EstadoCheckpointLote.CONCLUIDO,
            EstadoCheckpointLote.FALHA_PARCIAL,
        }
    ),
    EstadoCheckpointLote.CONCLUIDO: frozenset(),
    EstadoCheckpointLote.QUARENTENA: frozenset(),
}

DDL_CHECKPOINTS_BRONZE: Final[str] = """
CREATE TABLE IF NOT EXISTS enl_checkpoints_bronze (
    id_lote TEXT PRIMARY KEY,
    identificador_feed TEXT NOT NULL,
    bucket_destino TEXT NOT NULL,
    chave_payload_bruto TEXT NOT NULL,
    sha256_payload TEXT NOT NULL,
    estado TEXT NOT NULL,
    total_itens_esperados INTEGER NOT NULL,
    total_itens_gravados INTEGER NOT NULL,
    mensagem_erro TEXT,
    criado_em_utc TEXT NOT NULL,
    atualizado_em_utc TEXT NOT NULL
)
"""


@final
@dataclass(frozen=True)
class CheckpointLoteBronze:
    """Registro persistido do estado e progresso de um lote na Camada Bronze."""

    id_lote: str
    identificador_feed: str
    bucket_destino: str
    chave_payload_bruto: str
    sha256_payload: str
    estado: EstadoCheckpointLote
    total_itens_esperados: int
    total_itens_gravados: int
    mensagem_erro: str | None
    criado_em_utc: datetime
    atualizado_em_utc: datetime


@final
class RepositorioCheckpointsBronzeSql:
    """Persistência relacional de checkpoints Bronze com validação de transições."""

    def __init__(self, caminho_banco: str) -> None:
        self._caminho_banco = caminho_banco
        try:
            self._conexao = sqlite3.connect(caminho_banco)
            with self._conexao:
                self._conexao.execute(DDL_CHECKPOINTS_BRONZE)
        except sqlite3.Error as erro:
            raise ErroPersistenciaOperacional(
                f"Falha ao inicializar checkpoints Bronze SQL em '{caminho_banco}'."
            ) from erro

    def fechar(self) -> None:
        """Encerra a conexão SQL aberta."""
        self._conexao.close()

    def registrar_ou_obter_lote(
        self,
        *,
        id_lote: str,
        identificador_feed: str,
        bucket_destino: str,
        chave_payload_bruto: str,
        sha256_payload: str,
        total_itens_esperados: int,
    ) -> CheckpointLoteBronze:
        """Cria um novo checkpoint `INICIADO` ou retorna o existente para `id_lote`."""
        existente = self.obter_lote(id_lote)
        if existente is not None:
            return existente

        agora = obter_utc_agora()
        with self._conexao:
            self._conexao.execute(
                """
                INSERT INTO enl_checkpoints_bronze (
                    id_lote,
                    identificador_feed,
                    bucket_destino,
                    chave_payload_bruto,
                    sha256_payload,
                    estado,
                    total_itens_esperados,
                    total_itens_gravados,
                    mensagem_erro,
                    criado_em_utc,
                    atualizado_em_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    id_lote,
                    identificador_feed,
                    bucket_destino,
                    chave_payload_bruto,
                    sha256_payload,
                    EstadoCheckpointLote.INICIADO.value,
                    total_itens_esperados,
                    0,
                    None,
                    agora.isoformat(),
                    agora.isoformat(),
                ),
            )

        return CheckpointLoteBronze(
            id_lote=id_lote,
            identificador_feed=identificador_feed,
            bucket_destino=bucket_destino,
            chave_payload_bruto=chave_payload_bruto,
            sha256_payload=sha256_payload,
            estado=EstadoCheckpointLote.INICIADO,
            total_itens_esperados=total_itens_esperados,
            total_itens_gravados=0,
            mensagem_erro=None,
            criado_em_utc=agora,
            atualizado_em_utc=agora,
        )

    def obter_lote(self, id_lote: str) -> CheckpointLoteBronze | None:
        """Consulta um checkpoint pelo identificador do lote."""
        cursor = self._conexao.execute(
            """
            SELECT
                id_lote,
                identificador_feed,
                bucket_destino,
                chave_payload_bruto,
                sha256_payload,
                estado,
                total_itens_esperados,
                total_itens_gravados,
                mensagem_erro,
                criado_em_utc,
                atualizado_em_utc
            FROM enl_checkpoints_bronze
            WHERE id_lote = ?
            """,
            (id_lote,),
        )
        linha = cursor.fetchone()
        if linha is None:
            return None
        return self._montar_checkpoint(linha)

    def atualizar_estado_lote(
        self,
        *,
        id_lote: str,
        novo_estado: EstadoCheckpointLote,
        total_itens_esperados: int | None = None,
        total_itens_gravados: int | None = None,
        mensagem_erro: str | None = None,
    ) -> CheckpointLoteBronze:
        """Aplica transição validada de estado no checkpoint do lote."""
        atual = self.obter_lote(id_lote)
        if atual is None:
            raise ErroTransicaoCheckpoint(
                f"Lote Bronze '{id_lote}' não encontrado para transição de estado."
            )

        if atual.estado != novo_estado:
            permitidos = TRANSICOES_PERMITIDAS.get(atual.estado, frozenset())
            if novo_estado not in permitidos:
                raise ErroTransicaoCheckpoint(
                    f"Transição inválida para o lote '{id_lote}': "
                    f"'{atual.estado.value}' -> '{novo_estado.value}'."
                )

        esperados = (
            total_itens_esperados
            if total_itens_esperados is not None
            else atual.total_itens_esperados
        )
        gravados = (
            total_itens_gravados
            if total_itens_gravados is not None
            else atual.total_itens_gravados
        )
        erro_final = mensagem_erro if mensagem_erro is not None else atual.mensagem_erro
        agora = obter_utc_agora()

        with self._conexao:
            self._conexao.execute(
                """
                UPDATE enl_checkpoints_bronze
                SET estado = ?,
                    total_itens_esperados = ?,
                    total_itens_gravados = ?,
                    mensagem_erro = ?,
                    atualizado_em_utc = ?
                WHERE id_lote = ?
                """,
                (
                    novo_estado.value,
                    esperados,
                    gravados,
                    erro_final,
                    agora.isoformat(),
                    id_lote,
                ),
            )

        return CheckpointLoteBronze(
            id_lote=atual.id_lote,
            identificador_feed=atual.identificador_feed,
            bucket_destino=atual.bucket_destino,
            chave_payload_bruto=atual.chave_payload_bruto,
            sha256_payload=atual.sha256_payload,
            estado=novo_estado,
            total_itens_esperados=esperados,
            total_itens_gravados=gravados,
            mensagem_erro=erro_final,
            criado_em_utc=atual.criado_em_utc,
            atualizado_em_utc=agora,
        )

    def listar_lotes_incompletos(self) -> tuple[CheckpointLoteBronze, ...]:
        """Lista lotes que ainda não atingiram estado terminal (`CONCLUIDO` ou `QUARENTENA`)."""
        cursor = self._conexao.execute(
            """
            SELECT
                id_lote,
                identificador_feed,
                bucket_destino,
                chave_payload_bruto,
                sha256_payload,
                estado,
                total_itens_esperados,
                total_itens_gravados,
                mensagem_erro,
                criado_em_utc,
                atualizado_em_utc
            FROM enl_checkpoints_bronze
            WHERE estado NOT IN (?, ?)
            ORDER BY criado_em_utc ASC
            """,
            (
                EstadoCheckpointLote.CONCLUIDO.value,
                EstadoCheckpointLote.QUARENTENA.value,
            ),
        )
        return tuple(self._montar_checkpoint(linha) for linha in cursor.fetchall())

    @staticmethod
    def _montar_checkpoint(linha: tuple[object, ...]) -> CheckpointLoteBronze:
        return CheckpointLoteBronze(
            id_lote=str(linha[0]),
            identificador_feed=str(linha[1]),
            bucket_destino=str(linha[2]),
            chave_payload_bruto=str(linha[3]),
            sha256_payload=str(linha[4]),
            estado=EstadoCheckpointLote(str(linha[5])),
            total_itens_esperados=int(str(linha[6])),
            total_itens_gravados=int(str(linha[7])),
            mensagem_erro=str(linha[8]) if linha[8] is not None else None,
            criado_em_utc=datetime.fromisoformat(str(linha[9])),
            atualizado_em_utc=datetime.fromisoformat(str(linha[10])),
        )
