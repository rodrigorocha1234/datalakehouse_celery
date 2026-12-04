"""Modelos e carregador de configuração das camadas Silver e Gold (Medallion)."""

from dataclasses import dataclass
from pathlib import Path
from typing import final

from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.validadores_yaml import (
    obter_booleano_obrigatorio,
    obter_decimal_obrigatorio,
    obter_inteiro_obrigatorio,
    obter_lista_textos,
    obter_mapa_obrigatorio,
    obter_texto_obrigatorio,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


@final
@dataclass(frozen=True)
class ConfiguracaoMedallion:
    """Configuração validada das camadas Silver e Gold em `config/camadas_medallion.yaml`."""

    bucket_bronze: str
    bucket_silver: str
    bucket_gold: str
    bucket_quarentena: str
    prefixo_silver: str
    prefixo_quarentena_silver: str
    prefixo_gold_dimensoes: str
    prefixo_gold_fatos: str
    prefixo_gold_marts: str
    formato_arquivos: str
    exigir_url_https: bool
    tamanho_minimo_titulo: int
    remover_parametros_rastreamento_url: bool
    bloquear_schema_drift_campos_desconhecidos: bool
    campos_obrigatorios_bronze: tuple[str, ...]
    taxa_minima_aprovacao_lote: float
    regras_qualidade_ativas: tuple[str, ...]
    dimensoes_gold: tuple[str, ...]
    fatos_gold: tuple[str, ...]
    marts_gold: tuple[str, ...]

    def __post_init__(self) -> None:
        for bucket in (
            self.bucket_bronze,
            self.bucket_silver,
            self.bucket_gold,
            self.bucket_quarentena,
        ):
            if not bucket.startswith("enl-"):
                raise ErroValidacaoConfiguracao(
                    f"Bucket Medallion '{bucket}' deve iniciar com o prefixo 'enl-'."
                )
        if self.tamanho_minimo_titulo <= 0:
            raise ErroValidacaoConfiguracao(
                "tamanho_minimo_titulo deve ser maior que zero."
            )
        if not (0.0 <= self.taxa_minima_aprovacao_lote <= 1.0):
            raise ErroValidacaoConfiguracao(
                "taxa_minima_aprovacao_lote deve estar entre 0.0 e 1.0."
            )
        if not self.campos_obrigatorios_bronze:
            raise ErroValidacaoConfiguracao(
                "campos_obrigatorios_bronze não pode ser vazio."
            )


def carregar_configuracao_medallion_padrao(
    caminho_arquivo: str | Path,
) -> ConfiguracaoMedallion:
    """Carrega e valida `config/camadas_medallion.yaml` de forma fortemente tipada."""
    raiz = CarregadorConfiguracao.carregar_mapa_yaml(Path(caminho_arquivo))
    medallion = obter_mapa_obrigatorio(raiz, "medallion", "raiz")
    armazenamento = obter_mapa_obrigatorio(medallion, "armazenamento", "medallion")
    regras = obter_mapa_obrigatorio(medallion, "regras_silver", "medallion")
    qualidade = obter_mapa_obrigatorio(
        medallion, "qualidade_great_expectations", "medallion"
    )
    catalogo = obter_mapa_obrigatorio(medallion, "catalogo_gold", "medallion")

    return ConfiguracaoMedallion(
        bucket_bronze=obter_texto_obrigatorio(
            armazenamento, "bucket_bronze", "medallion.armazenamento"
        ),
        bucket_silver=obter_texto_obrigatorio(
            armazenamento, "bucket_silver", "medallion.armazenamento"
        ),
        bucket_gold=obter_texto_obrigatorio(
            armazenamento, "bucket_gold", "medallion.armazenamento"
        ),
        bucket_quarentena=obter_texto_obrigatorio(
            armazenamento, "bucket_quarentena", "medallion.armazenamento"
        ),
        prefixo_silver=obter_texto_obrigatorio(
            armazenamento, "prefixo_silver", "medallion.armazenamento"
        ),
        prefixo_quarentena_silver=obter_texto_obrigatorio(
            armazenamento, "prefixo_quarentena_silver", "medallion.armazenamento"
        ),
        prefixo_gold_dimensoes=obter_texto_obrigatorio(
            armazenamento, "prefixo_gold_dimensoes", "medallion.armazenamento"
        ),
        prefixo_gold_fatos=obter_texto_obrigatorio(
            armazenamento, "prefixo_gold_fatos", "medallion.armazenamento"
        ),
        prefixo_gold_marts=obter_texto_obrigatorio(
            armazenamento, "prefixo_gold_marts", "medallion.armazenamento"
        ),
        formato_arquivos=obter_texto_obrigatorio(
            armazenamento, "formato_arquivos", "medallion.armazenamento"
        ),
        exigir_url_https=obter_booleano_obrigatorio(
            regras, "exigir_url_https", "medallion.regras_silver"
        ),
        tamanho_minimo_titulo=obter_inteiro_obrigatorio(
            regras, "tamanho_minimo_titulo", "medallion.regras_silver"
        ),
        remover_parametros_rastreamento_url=obter_booleano_obrigatorio(
            regras, "remover_parametros_rastreamento_url", "medallion.regras_silver"
        ),
        bloquear_schema_drift_campos_desconhecidos=obter_booleano_obrigatorio(
            regras,
            "bloquear_schema_drift_campos_desconhecidos",
            "medallion.regras_silver",
        ),
        campos_obrigatorios_bronze=obter_lista_textos(
            regras, "campos_obrigatorios_bronze", "medallion.regras_silver"
        ),
        taxa_minima_aprovacao_lote=obter_decimal_obrigatorio(
            qualidade,
            "taxa_minima_aprovacao_lote",
            "medallion.qualidade_great_expectations",
        ),
        regras_qualidade_ativas=obter_lista_textos(
            qualidade,
            "regras_ativas",
            "medallion.qualidade_great_expectations",
        ),
        dimensoes_gold=obter_lista_textos(
            catalogo, "dimensoes", "medallion.catalogo_gold"
        ),
        fatos_gold=obter_lista_textos(catalogo, "fatos", "medallion.catalogo_gold"),
        marts_gold=obter_lista_textos(catalogo, "marts", "medallion.catalogo_gold"),
    )
