"""Limitador de taxa por domínio usando janela deslizante de 60 segundos."""

import time
from collections import deque
from collections.abc import Callable
from typing import Final, final

from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroLimiteTaxaDominio,
    ErroValidacaoConfiguracao,
)

JANELA_RATE_LIMIT_SEGUNDOS: Final[float] = 60.0


@final
class LimitadorTaxaDominio:
    """Controla a taxa máxima de requisições por minuto por domínio de destino."""

    def __init__(
        self,
        maximo_requisicoes_por_minuto: int,
        relogio_monotonico: Callable[[], float] = time.monotonic,
    ) -> None:
        if maximo_requisicoes_por_minuto <= 0:
            raise ErroValidacaoConfiguracao(
                "O limite de requisições por minuto deve ser maior que zero."
            )
        self._maximo_por_minuto = maximo_requisicoes_por_minuto
        self._relogio = relogio_monotonico
        self._acessos_por_dominio: dict[str, deque[float]] = {}

    @property
    def maximo_requisicoes_por_minuto(self) -> int:
        """Limite configurado de requisições por minuto por domínio."""
        return self._maximo_por_minuto

    def registrar_acesso(self, dominio: str) -> None:
        """Registra um acesso ao domínio ou lança ErroLimiteTaxaDominio se excedido."""
        chave_dominio = dominio.strip().lower()
        agora = self._relogio()
        janela = self._acessos_por_dominio.setdefault(chave_dominio, deque())

        while janela and (agora - janela[0]) >= JANELA_RATE_LIMIT_SEGUNDOS:
            janela.popleft()

        if len(janela) >= self._maximo_por_minuto:
            raise ErroLimiteTaxaDominio(
                f"Limite de {self._maximo_por_minuto} requisições/minuto excedido "
                f"para o domínio '{chave_dominio}'."
            )

        janela.append(agora)
