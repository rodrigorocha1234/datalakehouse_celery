"""Política de retentativas exponenciais com jitter e suporte a Retry-After."""

import random
from collections.abc import Callable
from typing import final

from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


@final
class PoliticaRetentativa:
    """Calcula atrasos de retentativa exponenciais limitados e com jitter opcional."""

    def __init__(
        self,
        maximo_tentativas: int,
        recuo_base_segundos: int,
        recuo_maximo_segundos: int,
        jitter_ativo: bool = True,
        gerador_jitter: Callable[[float, float], float] | None = None,
    ) -> None:
        if maximo_tentativas <= 0:
            raise ErroValidacaoConfiguracao(
                "O máximo de tentativas deve ser maior que zero."
            )
        if recuo_base_segundos < 0 or recuo_maximo_segundos < 0:
            raise ErroValidacaoConfiguracao(
                "Os valores de recuo de retentativa não podem ser negativos."
            )
        self._maximo_tentativas = maximo_tentativas
        self._recuo_base_segundos = recuo_base_segundos
        self._recuo_maximo_segundos = max(recuo_base_segundos, recuo_maximo_segundos)
        self._jitter_ativo = jitter_ativo
        self._gerador_jitter = (
            gerador_jitter if gerador_jitter is not None else random.uniform
        )

    @property
    def maximo_tentativas(self) -> int:
        """Número máximo de tentativas (incluindo a tentativa inicial)."""
        return self._maximo_tentativas

    def calcular_atraso_segundos(
        self,
        tentativa_atual: int,
        retry_after_segundos: float | None = None,
    ) -> float:
        """Calcula o atraso em segundos antes da próxima tentativa."""
        if retry_after_segundos is not None and retry_after_segundos > 0:
            return min(float(retry_after_segundos), float(self._recuo_maximo_segundos))

        exponente = max(0, tentativa_atual - 1)
        atraso_bruto = float(self._recuo_base_segundos) * float(2**exponente)
        atraso_limitado = min(atraso_bruto, float(self._recuo_maximo_segundos))

        if not self._jitter_ativo or atraso_limitado <= 0.0:
            return round(atraso_limitado, 2)

        minimo = atraso_limitado * 0.5
        return round(self._gerador_jitter(minimo, atraso_limitado), 2)
