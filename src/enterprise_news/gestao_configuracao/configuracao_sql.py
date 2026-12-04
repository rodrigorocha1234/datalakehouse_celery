"""Modelos e carregador de configuração da Camada SQL (Trino e dbt Core)."""

from dataclasses import dataclass
from pathlib import Path
from typing import final

from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.validadores_yaml import (
    obter_inteiro_obrigatorio,
    obter_lista_textos,
    obter_mapa_obrigatorio,
    obter_texto_obrigatorio,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


@final
@dataclass(frozen=True)
class ConfiguracaoSql:
    """Configuração validada de Trino e dbt Core carregada de `config/camada_sql.yaml`."""

    host_trino: str
    porta_trino: int
    usuario_trino: str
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
    tipos_testes_obrigatorios_dbt: tuple[str, ...]
    consultas_analiticas: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.porta_trino <= 0:
            raise ErroValidacaoConfiguracao("A porta do Trino deve ser maior que zero.")
        if not self.catalogo_silver.startswith("enl_"):
            raise ErroValidacaoConfiguracao(
                f"Catálogo Silver '{self.catalogo_silver}' deve iniciar com 'enl_'."
            )
        if not self.catalogo_gold.startswith("enl_"):
            raise ErroValidacaoConfiguracao(
                f"Catálogo Gold '{self.catalogo_gold}' deve iniciar com 'enl_'."
            )
        if not self.modelos_obrigatorios_dbt:
            raise ErroValidacaoConfiguracao(
                "A lista de modelos obrigatórios dbt não pode ser vazia."
            )


def carregar_configuracao_sql_padrao(caminho_arquivo: str | Path) -> ConfiguracaoSql:
    """Carrega e valida `config/camada_sql.yaml` de forma fortemente tipada."""
    raiz = CarregadorConfiguracao.carregar_mapa_yaml(Path(caminho_arquivo))
    camada_sql = obter_mapa_obrigatorio(raiz, "camada_sql", "raiz")
    trino = obter_mapa_obrigatorio(camada_sql, "trino", "camada_sql")
    dbt = obter_mapa_obrigatorio(camada_sql, "dbt", "camada_sql")

    return ConfiguracaoSql(
        host_trino=obter_texto_obrigatorio(trino, "host", "camada_sql.trino"),
        porta_trino=obter_inteiro_obrigatorio(trino, "porta", "camada_sql.trino"),
        usuario_trino=obter_texto_obrigatorio(trino, "usuario", "camada_sql.trino"),
        catalogo_silver=obter_texto_obrigatorio(
            trino, "catalogo_silver", "camada_sql.trino"
        ),
        schema_silver=obter_texto_obrigatorio(
            trino, "schema_silver", "camada_sql.trino"
        ),
        catalogo_gold=obter_texto_obrigatorio(
            trino, "catalogo_gold", "camada_sql.trino"
        ),
        schema_gold=obter_texto_obrigatorio(trino, "schema_gold", "camada_sql.trino"),
        diretorio_catalogos_trino=obter_texto_obrigatorio(
            trino, "diretorio_catalogos", "camada_sql.trino"
        ),
        catalogos_obrigatorios=obter_lista_textos(
            trino, "catalogos_obrigatorios", "camada_sql.trino"
        ),
        nome_projeto_dbt=obter_texto_obrigatorio(
            dbt, "nome_projeto", "camada_sql.dbt"
        ),
        diretorio_projeto_dbt=obter_texto_obrigatorio(
            dbt, "diretorio_projeto", "camada_sql.dbt"
        ),
        perfil_dbt=obter_texto_obrigatorio(dbt, "perfil", "camada_sql.dbt"),
        target_padrao_dbt=obter_texto_obrigatorio(
            dbt, "target_padrao", "camada_sql.dbt"
        ),
        camadas_modelos_dbt=obter_lista_textos(
            dbt, "camadas_modelos", "camada_sql.dbt"
        ),
        modelos_obrigatorios_dbt=obter_lista_textos(
            dbt, "modelos_obrigatorios", "camada_sql.dbt"
        ),
        tipos_testes_obrigatorios_dbt=obter_lista_textos(
            dbt, "tipos_testes_obrigatorios", "camada_sql.dbt"
        ),
        consultas_analiticas=obter_lista_textos(
            camada_sql, "consultas_analiticas", "camada_sql"
        ),
    )
