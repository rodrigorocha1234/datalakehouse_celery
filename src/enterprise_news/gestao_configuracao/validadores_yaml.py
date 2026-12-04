"""Validadores e conversores fortemente tipados para estruturas YAML."""

from typing import TypeAlias
from urllib.parse import urlparse

from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao

ValorYaml: TypeAlias = (
    str | int | float | bool | None | list["ValorYaml"] | dict[str, "ValorYaml"]
)
MapaYaml: TypeAlias = dict[str, ValorYaml]


def converter_valor_yaml(valor_bruto: object, contexto: str) -> ValorYaml:
    """Converte um objeto desserializado de YAML para o tipo recursivo ValorYaml."""
    if valor_bruto is None or isinstance(valor_bruto, (str, int, float, bool)):
        return valor_bruto

    if isinstance(valor_bruto, list):
        return [
            converter_valor_yaml(item, f"{contexto}[{indice}]")
            for indice, item in enumerate(valor_bruto)
        ]

    if isinstance(valor_bruto, dict):
        mapa_tipado: MapaYaml = {}
        for chave, valor in valor_bruto.items():
            if not isinstance(chave, str):
                raise ErroValidacaoConfiguracao(
                    f"Chave YAML inválida em '{contexto}': "
                    f"esperado str, obtido {type(chave).__name__}."
                )
            mapa_tipado[chave] = converter_valor_yaml(valor, f"{contexto}.{chave}")
        return mapa_tipado

    raise ErroValidacaoConfiguracao(
        f"Tipo YAML não suportado em '{contexto}': {type(valor_bruto).__name__}."
    )


def obter_mapa_obrigatorio(mapa: MapaYaml, chave: str, contexto: str) -> MapaYaml:
    """Extrai um submapeamento obrigatório de um mapa YAML."""
    valor = mapa.get(chave)
    if not isinstance(valor, dict):
        raise ErroValidacaoConfiguracao(
            f"Campo '{contexto}.{chave}' deve ser um mapeamento YAML."
        )
    return valor


def obter_texto_obrigatorio(mapa: MapaYaml, chave: str, contexto: str) -> str:
    """Extrai uma string não vazia obrigatória de um mapa YAML."""
    valor = mapa.get(chave)
    if not isinstance(valor, str) or not valor.strip():
        raise ErroValidacaoConfiguracao(
            f"Campo '{contexto}.{chave}' deve ser uma string não vazia."
        )
    return valor.strip()


def obter_texto_opcional(
    mapa: MapaYaml,
    chave: str,
    padrao: str,
    contexto: str,
) -> str:
    """Extrai uma string opcional de um mapa YAML, usando o padrão se ausente."""
    if chave not in mapa or mapa[chave] is None:
        return padrao
    return obter_texto_obrigatorio(mapa, chave, contexto)


def obter_inteiro_obrigatorio(mapa: MapaYaml, chave: str, contexto: str) -> int:
    """Extrai um inteiro obrigatório de um mapa YAML (rejeitando bool)."""
    valor = mapa.get(chave)
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ErroValidacaoConfiguracao(
            f"Campo '{contexto}.{chave}' deve ser um número inteiro."
        )
    return valor


def obter_decimal_obrigatorio(mapa: MapaYaml, chave: str, contexto: str) -> float:
    """Extrai um número decimal (float ou int) obrigatório de um mapa YAML."""
    valor = mapa.get(chave)
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ErroValidacaoConfiguracao(
            f"Campo '{contexto}.{chave}' deve ser um número decimal."
        )
    return float(valor)


def obter_inteiro_opcional(
    mapa: MapaYaml,
    chave: str,
    padrao: int,
    contexto: str,
) -> int:
    """Extrai um inteiro opcional de um mapa YAML, usando o padrão se ausente."""
    if chave not in mapa or mapa[chave] is None:
        return padrao
    return obter_inteiro_obrigatorio(mapa, chave, contexto)


def obter_booleano_obrigatorio(mapa: MapaYaml, chave: str, contexto: str) -> bool:
    """Extrai um booleano obrigatório de um mapa YAML."""
    valor = mapa.get(chave)
    if not isinstance(valor, bool):
        raise ErroValidacaoConfiguracao(
            f"Campo '{contexto}.{chave}' deve ser um booleano."
        )
    return valor


def obter_booleano_opcional(
    mapa: MapaYaml,
    chave: str,
    padrao: bool,
    contexto: str,
) -> bool:
    """Extrai um booleano opcional de um mapa YAML, usando o padrão se ausente."""
    if chave not in mapa or mapa[chave] is None:
        return padrao
    return obter_booleano_obrigatorio(mapa, chave, contexto)


def obter_lista_textos(mapa: MapaYaml, chave: str, contexto: str) -> tuple[str, ...]:
    """Extrai uma lista obrigatória de strings não vazias de um mapa YAML."""
    valor = mapa.get(chave)
    if not isinstance(valor, list):
        raise ErroValidacaoConfiguracao(
            f"Campo '{contexto}.{chave}' deve ser uma lista de textos."
        )

    itens: list[str] = []
    for indice, item in enumerate(valor):
        if not isinstance(item, str) or not item.strip():
            raise ErroValidacaoConfiguracao(
                f"Item '{contexto}.{chave}[{indice}]' deve ser uma string não vazia."
            )
        itens.append(item.strip())
    return tuple(itens)


def obter_lista_mapas(mapa: MapaYaml, chave: str, contexto: str) -> tuple[MapaYaml, ...]:
    """Extrai uma lista obrigatória de mapeamentos de um mapa YAML."""
    valor = mapa.get(chave)
    if not isinstance(valor, list):
        raise ErroValidacaoConfiguracao(
            f"Campo '{contexto}.{chave}' deve ser uma lista de objetos."
        )

    itens: list[MapaYaml] = []
    for indice, item in enumerate(valor):
        if not isinstance(item, dict):
            raise ErroValidacaoConfiguracao(
                f"Item '{contexto}.{chave}[{indice}]' deve ser um mapeamento YAML."
            )
        itens.append(item)
    return tuple(itens)


def validar_url_http(url: str, contexto: str) -> None:
    """Valida que a URL utiliza esquema http ou https e possui host válido."""
    analisada = urlparse(url)
    if analisada.scheme not in ("http", "https") or not analisada.netloc:
        raise ErroValidacaoConfiguracao(
            f"URL inválida em '{contexto}': '{url}'. Utilize esquema http ou https com host."
        )


def validar_url_https(url: str, contexto: str) -> None:
    """Valida que a URL utiliza obrigatoriamente esquema https e possui host válido."""
    analisada = urlparse(url)
    if analisada.scheme != "https" or not analisada.netloc:
        raise ErroValidacaoConfiguracao(
            f"URL inválida em '{contexto}': '{url}'. Utilize obrigatoriamente esquema https."
        )
