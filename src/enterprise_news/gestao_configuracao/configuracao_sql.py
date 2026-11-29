"""Modelos de configuração da camada SQL, catálogos Trino e projeto dbt Core."""

from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.validadores_yaml import (
    MapaYaml,
    extrair_inteiro_positivo,
    extrair_texto,
    garantir_mapa,
    garantir_sequencia,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


def _extrair_tupla_textos(mapa: MapaYaml, campo: str, contexto: str) -> tuple[str, ...]:
    seq = garantir_sequencia(mapa.get(campo), f"{contexto}.{campo}")
    itens: list[str] = []
    for indice, item in enumerate(seq):
        if not isinstance(item, str) or not item.strip():
            raise ErroValidacaoConfiguracao(
                f"Item '{contexto}.{campo}[{indice}]' deve ser texto não vazio."
            )
        itens.append(item.strip())
    if not itens:
        raise ErroValidacaoConfiguracao(f"Lista '{contexto}.{campo}' não pode ser vazia.")
    return tuple(itens)


@final
@dataclass(frozen=True)
class ConfiguracaoCamadaSql:
    """Configuração tipada de Trino e dbt Core carregada de config/camada_sql.yaml."""

    trino_host: str
    trino_porta: int
    trino_usuario: str
    catalogo_silver: str
    schema_silver: str
    catalogo_gold: str
    schema_gold: str
    diretorio_catalogos_trino: str
    catalogos_obrigatorios: tuple[str, ...]
    nome_projeto_dbt: str
    diretorio_projeto_dbt: str
    perfil_dbt: str
    target_padrao_dbt: str
    camadas_modelos_dbt: tuple[str, ...]
    modelos_obrigatorios_dbt: tuple[str, ...]
    tipos_testes_obrigatorios: tuple[str, ...]
    consultas_analiticas: tuple[str, ...]

    @classmethod
    def carregar_de_mapa(cls, raiz: MapaYaml) -> "ConfiguracaoCamadaSql":
        """Constrói e valida ConfiguracaoCamadaSql a partir do mapa YAML."""
        secao_sql = garantir_mapa(raiz.get("camada_sql"), "camada_sql")
        secao_trino = garantir_mapa(secao_sql.get("trino"), "camada_sql.trino")
        secao_dbt = garantir_mapa(secao_sql.get("dbt"), "camada_sql.dbt")

        dir_cat = extrair_texto(
            secao_trino, "diretorio_catalogos", "camada_sql.trino"
        )
        if not dir_cat.startswith("./volumes/enl_"):
            raise ErroValidacaoConfiguracao(
                "O diretório de catálogos Trino deve residir em './volumes/enl_*'."
            )

        return cls(
            trino_host=extrair_texto(secao_trino, "host", "camada_sql.trino"),
            trino_porta=extrair_inteiro_positivo(
                secao_trino, "porta", "camada_sql.trino"
            ),
            trino_usuario=extrair_texto(secao_trino, "usuario", "camada_sql.trino"),
            catalogo_silver=extrair_texto(
                secao_trino, "catalogo_silver", "camada_sql.trino"
            ),
            schema_silver=extrair_texto(
                secao_trino, "schema_silver", "camada_sql.trino"
            ),
            catalogo_gold=extrair_texto(
                secao_trino, "catalogo_gold", "camada_sql.trino"
            ),
            schema_gold=extrair_texto(
                secao_trino, "schema_gold", "camada_sql.trino"
            ),
            diretorio_catalogos_trino=dir_cat,
            catalogos_obrigatorios=_extrair_tupla_textos(
                secao_trino, "catalogos_obrigatorios", "camada_sql.trino"
            ),
            nome_projeto_dbt=extrair_texto(
                secao_dbt, "nome_projeto", "camada_sql.dbt"
            ),
            diretorio_projeto_dbt=extrair_texto(
                secao_dbt, "diretorio_projeto", "camada_sql.dbt"
            ),
            perfil_dbt=extrair_texto(secao_dbt, "perfil", "camada_sql.dbt"),
            target_padrao_dbt=extrair_texto(
                secao_dbt, "target_padrao", "camada_sql.dbt"
            ),
            camadas_modelos_dbt=_extrair_tupla_textos(
                secao_dbt, "camadas_modelos", "camada_sql.dbt"
            ),
            modelos_obrigatorios_dbt=_extrair_tupla_textos(
                secao_dbt, "modelos_obrigatorios", "camada_sql.dbt"
            ),
            tipos_testes_obrigatorios=_extrair_tupla_textos(
                secao_dbt, "tipos_testes_obrigatorios", "camada_sql.dbt"
            ),
            consultas_analiticas=_extrair_tupla_textos(
                secao_sql, "consultas_analiticas", "camada_sql"
            ),
        )

