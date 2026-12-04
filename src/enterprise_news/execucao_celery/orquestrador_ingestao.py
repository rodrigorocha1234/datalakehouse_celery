"""Orquestrador de ingestão RSS, agenda Celery Beat, rotas RabbitMQ, DLQ e métricas."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, final

from prometheus_client import Counter as ContadorPrometheus

from enterprise_news.execucao_celery.politica_retentativa import PoliticaRetentativa
from enterprise_news.gestao_configuracao.configuracao_rss import (
    ConfiguracaoFeedRss,
    ConfiguracaoRss,
)
from enterprise_news.ingestao_rss.coletor_feed import ColetorFeedRss
from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroAnaliseXmlRss,
    ErroConcorrenciaFeed,
    ErroLimiteTaxaDominio,
    ErroTransporteHttpRss,
    ErroValidacaoConfiguracao,
)
from enterprise_news.persistencia_operacional.modelos_operacionais import (
    EstadoHttpFeed,
    NoticiaRssExtraida,
    RegistroDlqFeed,
    RegistroExecucaoFeed,
    RepositorioOperacionalProtocolo,
    StatusExecucaoFeed,
)

NOME_TAREFA_INGESTAO_FEED: Final[str] = "enterprise_news.execucao_celery.ingerir_feed_rss"

REGISTRADOR_LOGS = logging.getLogger("enterprise_news.execucao_celery")

METRICA_EXECUCOES_FEED = ContadorPrometheus(
    "enl_rss_execucoes_total",
    "Total de execuções de ingestão RSS por feed e status operacional",
    ["identificador_feed", "status"],
)

METRICA_NOTICIAS_INGESTAO = ContadorPrometheus(
    "enl_rss_noticias_total",
    "Total de notícias processadas por feed e resultado de deduplicação",
    ["identificador_feed", "resultado"],
)


@final
@dataclass(frozen=True)
class EntradaAgendaBeat:
    """Entrada tipada de agendamento periódico para o Celery Beat."""

    nome_agendamento: str
    tarefa: str
    intervalo_segundos: int
    fila: str
    argumentos: tuple[str, ...]


@final
@dataclass(frozen=True)
class RelatorioDespachoLote:
    """Resumo consolidado do despacho em grupo de feeds RSS elegíveis."""

    total_feeds_configurados: int
    total_feeds_elegiveis: int
    total_sucesso: int
    total_nao_modificado: int
    total_falhas_isoladas: int
    resultados: tuple[RegistroExecucaoFeed, ...]


@final
class OrquestradorIngestaoRss:
    """Orquestra tarefas independentes por feed RSS com retries, lock, DLQ e métricas."""

    def __init__(
        self,
        configuracao_rss: ConfiguracaoRss,
        coletor_rss: ColetorFeedRss,
        repositorio_operacional: RepositorioOperacionalProtocolo,
        gerador_jitter: Callable[[float, float], float] | None = None,
        funcao_espera: Callable[[float], None] | None = None,
    ) -> None:
        self._configuracao_rss = configuracao_rss
        self._coletor_rss = coletor_rss
        self._repositorio = repositorio_operacional
        self._funcao_espera = funcao_espera
        self._politica_retentativa = PoliticaRetentativa(
            maximo_tentativas=configuracao_rss.maximo_tentativas,
            recuo_base_segundos=configuracao_rss.recuo_tentativa_segundos,
            recuo_maximo_segundos=configuracao_rss.recuo_maximo_segundos,
            jitter_ativo=configuracao_rss.jitter_tentativa,
            gerador_jitter=gerador_jitter,
        )
        self._mapa_feeds: dict[str, ConfiguracaoFeedRss] = {
            feed.identificador: feed for feed in configuracao_rss.feeds
        }

    def construir_agenda_beat(self) -> dict[str, EntradaAgendaBeat]:
        """Monta o dicionário de agendamento Celery Beat somente para feeds elegíveis."""
        agenda: dict[str, EntradaAgendaBeat] = {}
        for feed in self._configuracao_rss.iterar_feeds_elegiveis():
            nome_agendamento = f"enl_beat_rss_{feed.identificador}"
            agenda[nome_agendamento] = EntradaAgendaBeat(
                nome_agendamento=nome_agendamento,
                tarefa=NOME_TAREFA_INGESTAO_FEED,
                intervalo_segundos=feed.intervalo_minutos * 60,
                fila=self._configuracao_rss.fila_celery,
                argumentos=(feed.identificador,),
            )
        return agenda

    def construir_rotas_celery(self) -> dict[str, dict[str, str]]:
        """Retorna as rotas dedicadas de filas exclusivas `enl.*` no RabbitMQ."""
        return {
            NOME_TAREFA_INGESTAO_FEED: {
                "queue": self._configuracao_rss.fila_celery,
                "routing_key": self._configuracao_rss.fila_celery,
            }
        }

    def executar_tarefa_feed(self, identificador_feed: str) -> RegistroExecucaoFeed:
        """Executa a ingestão isolada de um feed com lock, retries exponenciais e DLQ."""
        feed = self._obter_feed_ou_falhar(identificador_feed)
        lock_adquirido = self._repositorio.adquirir_bloqueio_feed(
            identificador_feed=feed.identificador,
            duracao_segundos=self._configuracao_rss.ttl_bloqueio_segundos,
        )
        if not lock_adquirido:
            REGISTRADOR_LOGS.warning(
                "Execução bloqueada por lock ativo para feed=%s",
                feed.identificador,
            )
            raise ErroConcorrenciaFeed(
                f"Feed '{feed.identificador}' já possui lock ativo em execução."
            )

        try:
            return self._executar_com_retentativas(feed)
        finally:
            self._repositorio.liberar_bloqueio_feed(feed.identificador)

    def despachar_grupo_feeds_elegiveis(self) -> RelatorioDespachoLote:
        """Executa um lote independente (group lógico) de feeds elegíveis isolando falhas."""
        feeds_elegiveis = tuple(self._configuracao_rss.iterar_feeds_elegiveis())
        resultados: list[RegistroExecucaoFeed] = []
        total_sucesso = 0
        total_nao_modificado = 0
        total_falhas_isoladas = 0

        for feed in feeds_elegiveis:
            try:
                registro = self.executar_tarefa_feed(feed.identificador)
            except ErroConcorrenciaFeed as erro:
                registro = RegistroExecucaoFeed(
                    identificador_feed=feed.identificador,
                    status=StatusExecucaoFeed.BLOQUEADO_CONCORRENCIA,
                    codigo_http=None,
                    noticias_inseridas=0,
                    noticias_duplicadas=0,
                    tentativas_executadas=0,
                    atrasos_retentativa_segundos=(),
                    encaminhado_dlq=False,
                    mensagem_erro=str(erro),
                )
                self._repositorio.registrar_execucao(registro)

            resultados.append(registro)
            if registro.status == StatusExecucaoFeed.SUCESSO:
                total_sucesso += 1
            elif registro.status == StatusExecucaoFeed.NAO_MODIFICADO_304:
                total_nao_modificado += 1
            else:
                total_falhas_isoladas += 1

        return RelatorioDespachoLote(
            total_feeds_configurados=len(self._configuracao_rss.feeds),
            total_feeds_elegiveis=len(feeds_elegiveis),
            total_sucesso=total_sucesso,
            total_nao_modificado=total_nao_modificado,
            total_falhas_isoladas=total_falhas_isoladas,
            resultados=tuple(resultados),
        )

    def _executar_com_retentativas(
        self,
        feed: ConfiguracaoFeedRss,
    ) -> RegistroExecucaoFeed:
        atrasos: list[float] = []
        maximo_tentativas = self._politica_retentativa.maximo_tentativas
        ultimo_erro: str = "Falha desconhecida"
        ultimo_codigo_http: int | None = None

        for tentativa in range(1, maximo_tentativas + 1):
            estado_anterior = self._repositorio.obter_estado_http(feed.identificador)
            try:
                coleta = self._coletor_rss.coletar_feed(feed, estado_anterior)
            except (
                ErroTransporteHttpRss,
                ErroAnaliseXmlRss,
                ErroLimiteTaxaDominio,
            ) as erro:
                ultimo_erro = str(erro)
                retry_after: float | None = None
                if isinstance(erro, ErroTransporteHttpRss):
                    ultimo_codigo_http = erro.codigo_http
                    retry_after = erro.tentar_novamente_apos_segundos
                else:
                    ultimo_codigo_http = None

                if tentativa < maximo_tentativas:
                    atraso = self._politica_retentativa.calcular_atraso_segundos(
                        tentativa_atual=tentativa,
                        retry_after_segundos=retry_after,
                    )
                    atrasos.append(atraso)
                    REGISTRADOR_LOGS.warning(
                        "Tentativa %d/%d falhou para feed=%s (erro=%s); "
                        "próxima tentativa em %.2fs",
                        tentativa,
                        maximo_tentativas,
                        feed.identificador,
                        ultimo_erro,
                        atraso,
                    )
                    if self._funcao_espera is not None:
                        self._funcao_espera(atraso)
                    continue

                return self._encaminhar_para_dlq(
                    feed=feed,
                    tentativas_executadas=tentativa,
                    atrasos=tuple(atrasos),
                    codigo_http=ultimo_codigo_http,
                    motivo=ultimo_erro,
                )

            return self._finalizar_coleta_sucesso(
                feed=feed,
                codigo_http=coleta.codigo_http,
                nao_modificado=coleta.nao_modificado,
                etag=coleta.etag,
                ultimo_modificado=coleta.ultimo_modificado,
                noticias=coleta.noticias,
                tentativas_executadas=tentativa,
                atrasos=tuple(atrasos),
            )

        return self._encaminhar_para_dlq(
            feed=feed,
            tentativas_executadas=maximo_tentativas,
            atrasos=tuple(atrasos),
            codigo_http=ultimo_codigo_http,
            motivo=ultimo_erro,
        )

    def _finalizar_coleta_sucesso(
        self,
        *,
        feed: ConfiguracaoFeedRss,
        codigo_http: int,
        nao_modificado: bool,
        etag: str | None,
        ultimo_modificado: str | None,
        noticias: tuple[NoticiaRssExtraida, ...],
        tentativas_executadas: int,
        atrasos: tuple[float, ...],
    ) -> RegistroExecucaoFeed:
        if etag is not None or ultimo_modificado is not None:
            self._repositorio.salvar_estado_http(
                EstadoHttpFeed(
                    identificador_feed=feed.identificador,
                    etag=etag,
                    ultimo_modificado=ultimo_modificado,
                )
            )

        if nao_modificado:
            registro_304 = RegistroExecucaoFeed(
                identificador_feed=feed.identificador,
                status=StatusExecucaoFeed.NAO_MODIFICADO_304,
                codigo_http=codigo_http,
                noticias_inseridas=0,
                noticias_duplicadas=0,
                tentativas_executadas=tentativas_executadas,
                atrasos_retentativa_segundos=atrasos,
                encaminhado_dlq=False,
            )
            self._repositorio.registrar_execucao(registro_304)
            METRICA_EXECUCOES_FEED.labels(
                identificador_feed=feed.identificador,
                status=registro_304.status.value,
            ).inc()
            REGISTRADOR_LOGS.info(
                "Feed=%s sem alterações (HTTP 304) em %d tentativa(s)",
                feed.identificador,
                tentativas_executadas,
            )
            return registro_304

        inseridas, duplicadas = self._repositorio.registrar_noticias(
            identificador_feed=feed.identificador,
            noticias=noticias,
        )
        registro_ok = RegistroExecucaoFeed(
            identificador_feed=feed.identificador,
            status=StatusExecucaoFeed.SUCESSO,
            codigo_http=codigo_http,
            noticias_inseridas=inseridas,
            noticias_duplicadas=duplicadas,
            tentativas_executadas=tentativas_executadas,
            atrasos_retentativa_segundos=atrasos,
            encaminhado_dlq=False,
        )
        self._repositorio.registrar_execucao(registro_ok)
        METRICA_EXECUCOES_FEED.labels(
            identificador_feed=feed.identificador,
            status=registro_ok.status.value,
        ).inc()
        METRICA_NOTICIAS_INGESTAO.labels(
            identificador_feed=feed.identificador,
            resultado="inserida",
        ).inc(inseridas)
        METRICA_NOTICIAS_INGESTAO.labels(
            identificador_feed=feed.identificador,
            resultado="duplicada",
        ).inc(duplicadas)
        REGISTRADOR_LOGS.info(
            "Feed=%s ingerido com sucesso (HTTP %d, inseridas=%d, duplicadas=%d, tentativas=%d)",
            feed.identificador,
            codigo_http,
            inseridas,
            duplicadas,
            tentativas_executadas,
        )
        return registro_ok

    def _encaminhar_para_dlq(
        self,
        *,
        feed: ConfiguracaoFeedRss,
        tentativas_executadas: int,
        atrasos: tuple[float, ...],
        codigo_http: int | None,
        motivo: str,
    ) -> RegistroExecucaoFeed:
        registro_dlq = RegistroDlqFeed(
            identificador_feed=feed.identificador,
            fila_dlq=self._configuracao_rss.fila_dlq,
            exchange_dlx=self._configuracao_rss.exchange_dlx,
            motivo=motivo,
            tentativas_executadas=tentativas_executadas,
            codigo_http=codigo_http,
        )
        self._repositorio.registrar_dlq(registro_dlq)

        registro_execucao = RegistroExecucaoFeed(
            identificador_feed=feed.identificador,
            status=StatusExecucaoFeed.ENVIADO_DLQ,
            codigo_http=codigo_http,
            noticias_inseridas=0,
            noticias_duplicadas=0,
            tentativas_executadas=tentativas_executadas,
            atrasos_retentativa_segundos=atrasos,
            encaminhado_dlq=True,
            mensagem_erro=motivo,
        )
        self._repositorio.registrar_execucao(registro_execucao)
        METRICA_EXECUCOES_FEED.labels(
            identificador_feed=feed.identificador,
            status=registro_execucao.status.value,
        ).inc()
        REGISTRADOR_LOGS.error(
            "Feed=%s encaminhado para DLQ=%s (exchange=%s) após %d tentativa(s): %s",
            feed.identificador,
            self._configuracao_rss.fila_dlq,
            self._configuracao_rss.exchange_dlx,
            tentativas_executadas,
            motivo,
        )
        return registro_execucao

    def _obter_feed_ou_falhar(self, identificador_feed: str) -> ConfiguracaoFeedRss:
        feed = self._mapa_feeds.get(identificador_feed)
        if feed is None:
            raise ErroValidacaoConfiguracao(
                f"Feed RSS '{identificador_feed}' não encontrado na configuração carregada."
            )
        return feed
