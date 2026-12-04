"""Camada de transporte HTTP fortemente tipada para coleta de feeds RSS."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, final, runtime_checkable

import requests

from enterprise_news.nucleo_dominio.excecoes_dominio import ErroTransporteHttpRss


@final
@dataclass(frozen=True)
class RespostaHttpBruta:
    """Resposta HTTP crua retornada pela camada de transporte."""

    codigo_status: int
    corpo_texto: str
    cabecalhos: Mapping[str, str]


@runtime_checkable
class TransporteHttpProtocolo(Protocol):
    """Protocolo de transporte HTTP para desacoplar rede e testes simulados."""

    def buscar_recurso(
        self,
        url: str,
        cabecalhos: Mapping[str, str],
        tempo_limite_segundos: int,
    ) -> RespostaHttpBruta:
        """Executa requisição GET com cabeçalhos e timeout explícito."""
        ...


@final
class TransporteHttpRequests:
    """Implementação concreta de transporte HTTP baseada em `requests.Session`."""

    def __init__(self, sessao: requests.Session | None = None) -> None:
        self._sessao = sessao if sessao is not None else requests.Session()

    def buscar_recurso(
        self,
        url: str,
        cabecalhos: Mapping[str, str],
        tempo_limite_segundos: int,
    ) -> RespostaHttpBruta:
        """Realiza requisição HTTP GET com timeout e tratamento de erros de rede."""
        try:
            resposta = self._sessao.get(
                url,
                headers=dict(cabecalhos),
                timeout=tempo_limite_segundos,
            )
        except requests.Timeout as erro:
            raise ErroTransporteHttpRss(
                f"Tempo limite excedido ({tempo_limite_segundos}s) ao acessar '{url}'."
            ) from erro
        except requests.RequestException as erro:
            raise ErroTransporteHttpRss(
                f"Falha de transporte HTTP ao acessar '{url}': {erro}"
            ) from erro

        cabecalhos_resposta = {str(chave): str(valor) for chave, valor in resposta.headers.items()}
        return RespostaHttpBruta(
            codigo_status=int(resposta.status_code),
            corpo_texto=str(resposta.text),
            cabecalhos=cabecalhos_resposta,
        )
