"""Implementação em memória do repositório operacional para testes e simulação."""

import time
from collections.abc import Callable
from typing import final

from enterprise_news.persistencia_operacional.modelos_operacionais import (
    EstadoHttpFeed,
    NoticiaRssExtraida,
    RegistroDlqFeed,
    RegistroExecucaoFeed,
)


@final
class RepositorioOperacionalMemoria:
    """Repositório operacional em memória com locks temporizados e deduplicação."""

    def __init__(
        self,
        relogio_monotonico: Callable[[], float] = time.monotonic,
    ) -> None:
        self._relogio = relogio_monotonico
        self._estados_http: dict[str, EstadoHttpFeed] = {}
        self._bloqueios_ate: dict[str, float] = {}
        self._chaves_por_feed: dict[str, set[str]] = {}
        self._execucoes: list[RegistroExecucaoFeed] = []
        self._registros_dlq: list[RegistroDlqFeed] = []

    def obter_estado_http(self, identificador_feed: str) -> EstadoHttpFeed | None:
        """Retorna o estado condicional HTTP salvo para o feed."""
        return self._estados_http.get(identificador_feed)

    def salvar_estado_http(self, estado: EstadoHttpFeed) -> None:
        """Salva ou atualiza o estado condicional HTTP do feed."""
        self._estados_http[estado.identificador_feed] = estado

    def adquirir_bloqueio_feed(
        self,
        identificador_feed: str,
        duracao_segundos: int,
    ) -> bool:
        """Tenta adquirir lock exclusivo para o feed; retorna False se ativo."""
        agora = self._relogio()
        expira_em = self._bloqueios_ate.get(identificador_feed)
        if expira_em is not None and expira_em > agora:
            return False
        self._bloqueios_ate[identificador_feed] = agora + float(duracao_segundos)
        return True

    def liberar_bloqueio_feed(self, identificador_feed: str) -> None:
        """Libera o bloqueio ativo do feed."""
        self._bloqueios_ate.pop(identificador_feed, None)

    def registrar_noticias(
        self,
        identificador_feed: str,
        noticias: tuple[NoticiaRssExtraida, ...],
    ) -> tuple[int, int]:
        """Deduplica e contabiliza notícias inseridas vs. duplicadas para o feed."""
        conhecidas = self._chaves_por_feed.setdefault(identificador_feed, set())
        inseridas = 0
        duplicadas = 0
        for noticia in noticias:
            if noticia.chave_deduplicacao in conhecidas:
                duplicadas += 1
            else:
                conhecidas.add(noticia.chave_deduplicacao)
                inseridas += 1
        return inseridas, duplicadas

    def registrar_execucao(self, registro: RegistroExecucaoFeed) -> None:
        """Armazena um registro de execução do feed."""
        self._execucoes.append(registro)

    def registrar_dlq(self, registro: RegistroDlqFeed) -> None:
        """Armazena um registro de encaminhamento à DLQ."""
        self._registros_dlq.append(registro)

    def listar_registros_dlq(self) -> tuple[RegistroDlqFeed, ...]:
        """Retorna todos os registros encaminhados à DLQ."""
        return tuple(self._registros_dlq)

    def listar_execucoes(self) -> tuple[RegistroExecucaoFeed, ...]:
        """Retorna o histórico completo de execuções."""
        return tuple(self._execucoes)
