"""Serviço da Camada Bronze com escrita idempotente em S3, quarentena e replay."""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import final

from enterprise_news.armazenamento_bronze.checkpoints_bronze import (
    EstadoCheckpointLote,
    RepositorioCheckpointsBronzeSql,
)
from enterprise_news.armazenamento_bronze.cliente_s3 import (
    ClienteObjectStorageProtocolo,
)
from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.configuracao_bronze import ConfiguracaoBronze
from enterprise_news.gestao_configuracao.configuracao_rss import ConfiguracaoFeedRss
from enterprise_news.ingestao_rss.analisador_xml import AnalisadorXmlRss
from enterprise_news.ingestao_rss.transporte_http import RespostaHttpBruta
from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroAnaliseXmlRss,
    ErroArmazenamentoObjetos,
    ErroTransicaoCheckpoint,
)
from enterprise_news.persistencia_operacional.modelos_operacionais import (
    NoticiaRssExtraida,
    obter_utc_agora,
)

REGISTRADOR_LOGS = logging.getLogger("enterprise_news.armazenamento_bronze")


def carregar_configuracao_bronze_padrao(caminho_arquivo: str | Path) -> ConfiguracaoBronze:
    """Carrega e valida a configuração YAML da Camada Bronze."""
    return CarregadorConfiguracao.carregar_configuracao_bronze(Path(caminho_arquivo))


@final
@dataclass(frozen=True)
class ResultadoPersistenciaBronze:
    """Resumo auditável da gravação ou replay de um lote na Camada Bronze."""

    id_lote: str
    identificador_feed: str
    bucket_destino: str
    chave_payload_bruto: str
    sha256_payload: str
    estado_final: EstadoCheckpointLote
    payload_novo_gravado: bool
    itens_novos_gravados: int
    itens_idempotentes_ignorados: int
    enviado_quarentena: bool
    chaves_itens_gravados: tuple[str, ...]


@final
class ServicoCamadaBronze:
    """Orquestra persistência bruta auditável em S3, checkpoints SQL, quarentena e replay."""

    def __init__(
        self,
        configuracao_bronze: ConfiguracaoBronze,
        cliente_s3: ClienteObjectStorageProtocolo,
        repositorio_checkpoints: RepositorioCheckpointsBronzeSql,
    ) -> None:
        self._config = configuracao_bronze
        self._cliente_s3 = cliente_s3
        self._checkpoints = repositorio_checkpoints

    def persistir_lote_bruto(
        self,
        feed: ConfiguracaoFeedRss,
        resposta: RespostaHttpBruta,
        momento_coleta_utc: datetime | None = None,
    ) -> ResultadoPersistenciaBronze:
        """Persiste payload original + itens auditáveis em S3 com idempotência total."""
        instante_utc = self._normalizar_utc(momento_coleta_utc)
        conteudo_bytes = resposta.corpo_texto.encode("utf-8")
        sha256_payload = hashlib.sha256(conteudo_bytes).hexdigest()
        id_lote = self._gerar_id_lote(feed.identificador, sha256_payload)
        data_particao = instante_utc.strftime("%Y-%m-%d")

        try:
            noticias = AnalisadorXmlRss.extrair_noticias(
                identificador_feed=feed.identificador,
                conteudo_xml=resposta.corpo_texto,
            )
        except ErroAnaliseXmlRss as erro:
            if not self._config.quarentenar_payload_invalido:
                raise
            return self._enviar_para_quarentena(
                feed=feed,
                id_lote=id_lote,
                data_particao=data_particao,
                conteudo_bytes=conteudo_bytes,
                sha256_payload=sha256_payload,
                codigo_http=resposta.codigo_status,
                instante_utc=instante_utc,
                motivo=str(erro),
            )

        prefixo_lote = self._montar_prefixo_lote(
            self._config.prefixo_objetos_bronze,
            feed.identificador,
            data_particao,
            id_lote,
        )
        chave_payload = f"{prefixo_lote}/payload.xml"

        checkpoint = self._checkpoints.registrar_ou_obter_lote(
            id_lote=id_lote,
            identificador_feed=feed.identificador,
            bucket_destino=self._config.bucket_bronze,
            chave_payload_bruto=chave_payload,
            sha256_payload=sha256_payload,
            total_itens_esperados=len(noticias),
        )

        metadados_payload: dict[str, str] = {
            "feed_id": feed.identificador,
            "batch_id": id_lote,
            "sha256": sha256_payload,
            "http_status": str(resposta.codigo_status),
            "source_url": feed.url,
            "collected_at_utc": instante_utc.isoformat(),
        }
        for chave_cabecalho, valor_cabecalho in resposta.cabecalhos.items():
            metadados_payload[f"http_{chave_cabecalho.lower()}"] = valor_cabecalho

        _, payload_novo = self._cliente_s3.gravar_objeto_idempotente(
            bucket=self._config.bucket_bronze,
            chave_objeto=chave_payload,
            conteudo_bytes=conteudo_bytes,
            tipo_conteudo="application/rss+xml",
            metadados=metadados_payload,
        )

        if checkpoint.estado == EstadoCheckpointLote.INICIADO:
            checkpoint = self._checkpoints.atualizar_estado_lote(
                id_lote=id_lote,
                novo_estado=EstadoCheckpointLote.PAYLOAD_GRAVADO,
                total_itens_esperados=len(noticias),
            )

        novos, ignorados, chaves_itens = self._gravar_itens_lote(
            id_lote=id_lote,
            identificador_feed=feed.identificador,
            prefixo_lote=prefixo_lote,
            sha256_payload=sha256_payload,
            noticias=noticias,
            instante_utc=instante_utc,
        )

        if checkpoint.estado != EstadoCheckpointLote.CONCLUIDO:
            checkpoint = self._checkpoints.atualizar_estado_lote(
                id_lote=id_lote,
                novo_estado=EstadoCheckpointLote.CONCLUIDO,
                total_itens_esperados=len(noticias),
                total_itens_gravados=len(noticias),
            )

        return ResultadoPersistenciaBronze(
            id_lote=id_lote,
            identificador_feed=feed.identificador,
            bucket_destino=self._config.bucket_bronze,
            chave_payload_bruto=chave_payload,
            sha256_payload=sha256_payload,
            estado_final=checkpoint.estado,
            payload_novo_gravado=payload_novo,
            itens_novos_gravados=novos,
            itens_idempotentes_ignorados=ignorados,
            enviado_quarentena=False,
            chaves_itens_gravados=chaves_itens,
        )

    def reprocessar_lote_desde_bronze(
        self,
        id_lote: str,
        momento_replay_utc: datetime | None = None,
    ) -> ResultadoPersistenciaBronze:
        """Reprocessa um lote incompleto diretamente a partir do payload bruto salvo no S3."""
        if not self._config.permitir_replay_lote_parcial:
            raise ErroTransicaoCheckpoint(
                "Replay de lotes parciais está desabilitado na configuração Bronze."
            )

        checkpoint = self._checkpoints.obter_lote(id_lote)
        if checkpoint is None:
            raise ErroTransicaoCheckpoint(
                f"Checkpoint do lote '{id_lote}' não encontrado para replay."
            )

        instante_utc = self._normalizar_utc(momento_replay_utc)
        checkpoint = self._checkpoints.atualizar_estado_lote(
            id_lote=id_lote,
            novo_estado=EstadoCheckpointLote.EM_REPLAY,
        )

        objeto_bruto = self._cliente_s3.ler_objeto(
            bucket=checkpoint.bucket_destino,
            chave_objeto=checkpoint.chave_payload_bruto,
        )
        if self._config.validar_checksum_sha256:
            hash_lido = hashlib.sha256(objeto_bruto.conteudo_bytes).hexdigest()
            if hash_lido != checkpoint.sha256_payload:
                raise ErroArmazenamentoObjetos(
                    f"Integridade violada no replay do lote '{id_lote}': "
                    f"esperado {checkpoint.sha256_payload}, lido {hash_lido}."
                )

        conteudo_xml = objeto_bruto.conteudo_bytes.decode("utf-8")
        noticias = AnalisadorXmlRss.extrair_noticias(
            identificador_feed=checkpoint.identificador_feed,
            conteudo_xml=conteudo_xml,
        )
        prefixo_lote = checkpoint.chave_payload_bruto.rsplit("/", maxsplit=1)[0]

        novos, ignorados, chaves_itens = self._gravar_itens_lote(
            id_lote=id_lote,
            identificador_feed=checkpoint.identificador_feed,
            prefixo_lote=prefixo_lote,
            sha256_payload=checkpoint.sha256_payload,
            noticias=noticias,
            instante_utc=instante_utc,
        )

        checkpoint = self._checkpoints.atualizar_estado_lote(
            id_lote=id_lote,
            novo_estado=EstadoCheckpointLote.CONCLUIDO,
            total_itens_esperados=len(noticias),
            total_itens_gravados=len(noticias),
        )

        REGISTRADOR_LOGS.info(
            "Replay do lote=%s concluído (novos=%d, ignorados=%d)",
            id_lote,
            novos,
            ignorados,
        )
        return ResultadoPersistenciaBronze(
            id_lote=id_lote,
            identificador_feed=checkpoint.identificador_feed,
            bucket_destino=checkpoint.bucket_destino,
            chave_payload_bruto=checkpoint.chave_payload_bruto,
            sha256_payload=checkpoint.sha256_payload,
            estado_final=checkpoint.estado,
            payload_novo_gravado=False,
            itens_novos_gravados=novos,
            itens_idempotentes_ignorados=ignorados,
            enviado_quarentena=False,
            chaves_itens_gravados=chaves_itens,
        )

    def _gravar_itens_lote(
        self,
        *,
        id_lote: str,
        identificador_feed: str,
        prefixo_lote: str,
        sha256_payload: str,
        noticias: tuple[NoticiaRssExtraida, ...],
        instante_utc: datetime,
    ) -> tuple[int, int, tuple[str, ...]]:
        itens_novos = 0
        itens_ignorados = 0
        chaves_gravadas: list[str] = []

        for noticia in noticias:
            chave_item = f"{prefixo_lote}/itens/{noticia.chave_deduplicacao}.json"
            documento_item: dict[str, str | None] = {
                "batch_id": id_lote,
                "feed_id": identificador_feed,
                "sha256_payload": sha256_payload,
                "chave_deduplicacao": noticia.chave_deduplicacao,
                "guid": noticia.guid,
                "titulo": noticia.titulo,
                "link": noticia.link,
                "resumo": noticia.resumo,
                "categoria": noticia.categoria,
                "publicado_em_utc": (
                    noticia.publicado_em_utc.isoformat()
                    if noticia.publicado_em_utc is not None
                    else None
                ),
                "coletado_em_utc": instante_utc.isoformat(),
            }
            bytes_item = json.dumps(
                documento_item, ensure_ascii=False, sort_keys=True
            ).encode("utf-8")
            metadados_item: dict[str, str] = {
                "feed_id": identificador_feed,
                "batch_id": id_lote,
                "chave_deduplicacao": noticia.chave_deduplicacao,
            }

            try:
                _, novo_gravado = self._cliente_s3.gravar_objeto_idempotente(
                    bucket=self._config.bucket_bronze,
                    chave_objeto=chave_item,
                    conteudo_bytes=bytes_item,
                    tipo_conteudo="application/json",
                    metadados=metadados_item,
                )
            except ErroArmazenamentoObjetos as erro:
                total_confirmados = itens_novos + itens_ignorados
                self._checkpoints.atualizar_estado_lote(
                    id_lote=id_lote,
                    novo_estado=EstadoCheckpointLote.FALHA_PARCIAL,
                    total_itens_esperados=len(noticias),
                    total_itens_gravados=total_confirmados,
                    mensagem_erro=str(erro),
                )
                REGISTRADOR_LOGS.error(
                    "Falha parcial no lote=%s após %d/%d item(ns): %s",
                    id_lote,
                    total_confirmados,
                    len(noticias),
                    erro,
                )
                raise

            if novo_gravado:
                itens_novos += 1
            else:
                itens_ignorados += 1
            chaves_gravadas.append(chave_item)

        return itens_novos, itens_ignorados, tuple(chaves_gravadas)

    def _enviar_para_quarentena(
        self,
        *,
        feed: ConfiguracaoFeedRss,
        id_lote: str,
        data_particao: str,
        conteudo_bytes: bytes,
        sha256_payload: str,
        codigo_http: int,
        instante_utc: datetime,
        motivo: str,
    ) -> ResultadoPersistenciaBronze:
        prefixo_quarentena = self._montar_prefixo_lote(
            self._config.prefixo_objetos_quarentena,
            feed.identificador,
            data_particao,
            id_lote,
        )
        chave_quarentena = f"{prefixo_quarentena}/payload_invalido.xml"

        self._checkpoints.registrar_ou_obter_lote(
            id_lote=id_lote,
            identificador_feed=feed.identificador,
            bucket_destino=self._config.bucket_quarentena,
            chave_payload_bruto=chave_quarentena,
            sha256_payload=sha256_payload,
            total_itens_esperados=0,
        )

        _, payload_novo = self._cliente_s3.gravar_objeto_idempotente(
            bucket=self._config.bucket_quarentena,
            chave_objeto=chave_quarentena,
            conteudo_bytes=conteudo_bytes,
            tipo_conteudo="application/xml",
            metadados={
                "feed_id": feed.identificador,
                "batch_id": id_lote,
                "sha256": sha256_payload,
                "http_status": str(codigo_http),
                "motivo_quarentena": motivo,
                "collected_at_utc": instante_utc.isoformat(),
            },
        )

        checkpoint = self._checkpoints.atualizar_estado_lote(
            id_lote=id_lote,
            novo_estado=EstadoCheckpointLote.QUARENTENA,
            total_itens_esperados=0,
            total_itens_gravados=0,
            mensagem_erro=motivo,
        )

        REGISTRADOR_LOGS.warning(
            "Payload inválido do feed=%s enviado para quarentena (%s): %s",
            feed.identificador,
            chave_quarentena,
            motivo,
        )
        return ResultadoPersistenciaBronze(
            id_lote=id_lote,
            identificador_feed=feed.identificador,
            bucket_destino=self._config.bucket_quarentena,
            chave_payload_bruto=chave_quarentena,
            sha256_payload=sha256_payload,
            estado_final=checkpoint.estado,
            payload_novo_gravado=payload_novo,
            itens_novos_gravados=0,
            itens_idempotentes_ignorados=0,
            enviado_quarentena=True,
            chaves_itens_gravados=(),
        )

    @staticmethod
    def _gerar_id_lote(identificador_feed: str, sha256_payload: str) -> str:
        semente = f"{identificador_feed}:{sha256_payload}".encode()
        return f"lote_{hashlib.sha256(semente).hexdigest()[:16]}"

    @staticmethod
    def _montar_prefixo_lote(
        prefixo_base: str,
        identificador_feed: str,
        data_particao: str,
        id_lote: str,
    ) -> str:
        base_limpa = prefixo_base.rstrip("/")
        return f"{base_limpa}/feed={identificador_feed}/dt={data_particao}/batch={id_lote}"

    @staticmethod
    def _normalizar_utc(momento: datetime | None) -> datetime:
        if momento is None:
            return obter_utc_agora()
        if momento.tzinfo is None:
            return momento.replace(tzinfo=UTC)
        return momento.astimezone(UTC)
