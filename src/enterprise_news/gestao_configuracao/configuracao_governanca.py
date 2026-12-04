"""Modelos e carregador de configuração de governança, OpenMetadata e LGPD."""

from dataclasses import dataclass
from pathlib import Path
from typing import final

from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.validadores_yaml import (
    obter_booleano_obrigatorio,
    obter_decimal_obrigatorio,
    obter_inteiro_obrigatorio,
    obter_lista_mapas,
    obter_lista_textos,
    obter_mapa_obrigatorio,
    obter_texto_obrigatorio,
    validar_url_http,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


@final
@dataclass(frozen=True)
class TermoGlossario:
    """Termo de negócio publicado no glossário do OpenMetadata."""

    identificador: str
    nome: str
    definicao: str
    owner: str
    classificacao_lgpd: str


@final
@dataclass(frozen=True)
class ConfiguracaoGovernanca:
    """Configuração validada de OpenMetadata, glossário, qualidade e LGPD."""

    api_url: str
    servico_banco_operacional: str
    servico_storage_lakehouse: str
    servico_trino_analitico: str
    servico_pipeline_orquestracao: str
    owner_padrao: str
    dominio_governanca: str
    nome_glossario: str
    termos_glossario: tuple[TermoGlossario, ...]
    ativos_obrigatorios: tuple[str, ...]
    limiar_minimo_completude: float
    limiar_minimo_validade: float
    limiar_minimo_unicidade: float
    atraso_maximo_frescor_segundos: float
    base_legal_lgpd: str
    licenciamento_rss: str
    minimizacao_ativa: bool
    campos_proibidos_pii: tuple[str, ...]
    dias_retencao_bronze: int
    dias_retencao_silver: int
    dias_retencao_gold: int
    dias_retencao_quarentena: int

    def __post_init__(self) -> None:
        validar_url_http(self.api_url, "governanca.openmetadata.api_url")
        if not self.ativos_obrigatorios:
            raise ErroValidacaoConfiguracao(
                "governanca.ativos_obrigatorios não pode ser vazio."
            )
        for nome, valor in (
            ("limiar_minimo_completude", self.limiar_minimo_completude),
            ("limiar_minimo_validade", self.limiar_minimo_validade),
            ("limiar_minimo_unicidade", self.limiar_minimo_unicidade),
        ):
            if not (0.0 <= valor <= 1.0):
                raise ErroValidacaoConfiguracao(
                    f"'{nome}' deve estar entre 0.0 e 1.0."
                )


def carregar_configuracao_governanca_padrao(
    caminho_arquivo: str | Path,
) -> ConfiguracaoGovernanca:
    """Carrega e valida `config/governanca_openmetadata.yaml`."""
    raiz = CarregadorConfiguracao.carregar_mapa_yaml(Path(caminho_arquivo))
    gov = obter_mapa_obrigatorio(raiz, "governanca", "raiz")
    om = obter_mapa_obrigatorio(gov, "openmetadata", "governanca")
    gloss = obter_mapa_obrigatorio(gov, "glossario", "governanca")
    qual = obter_mapa_obrigatorio(gov, "dimensoes_qualidade", "governanca")
    lgpd = obter_mapa_obrigatorio(gov, "lgpd_retencao", "governanca")

    termos_brutos = obter_lista_mapas(gloss, "termos", "governanca.glossario")
    termos = tuple(
        TermoGlossario(
            identificador=obter_texto_obrigatorio(t, "id", "glossario.termos"),
            nome=obter_texto_obrigatorio(t, "nome", "glossario.termos"),
            definicao=obter_texto_obrigatorio(t, "definicao", "glossario.termos"),
            owner=obter_texto_obrigatorio(t, "owner", "glossario.termos"),
            classificacao_lgpd=obter_texto_obrigatorio(
                t, "classificacao_lgpd", "glossario.termos"
            ),
        )
        for t in termos_brutos
    )

    return ConfiguracaoGovernanca(
        api_url=obter_texto_obrigatorio(om, "api_url", "governanca.openmetadata"),
        servico_banco_operacional=obter_texto_obrigatorio(
            om, "servico_banco_operacional", "governanca.openmetadata"
        ),
        servico_storage_lakehouse=obter_texto_obrigatorio(
            om, "servico_storage_lakehouse", "governanca.openmetadata"
        ),
        servico_trino_analitico=obter_texto_obrigatorio(
            om, "servico_trino_analitico", "governanca.openmetadata"
        ),
        servico_pipeline_orquestracao=obter_texto_obrigatorio(
            om, "servico_pipeline_orquestracao", "governanca.openmetadata"
        ),
        owner_padrao=obter_texto_obrigatorio(
            om, "owner_padrao", "governanca.openmetadata"
        ),
        dominio_governanca=obter_texto_obrigatorio(
            om, "dominio_governanca", "governanca.openmetadata"
        ),
        nome_glossario=obter_texto_obrigatorio(
            gloss, "nome_glossario", "governanca.glossario"
        ),
        termos_glossario=termos,
        ativos_obrigatorios=obter_lista_textos(
            gov, "ativos_obrigatorios", "governanca"
        ),
        limiar_minimo_completude=obter_decimal_obrigatorio(
            qual, "limiar_minimo_completude", "governanca.dimensoes_qualidade"
        ),
        limiar_minimo_validade=obter_decimal_obrigatorio(
            qual, "limiar_minimo_validade", "governanca.dimensoes_qualidade"
        ),
        limiar_minimo_unicidade=obter_decimal_obrigatorio(
            qual, "limiar_minimo_unicidade", "governanca.dimensoes_qualidade"
        ),
        atraso_maximo_frescor_segundos=obter_decimal_obrigatorio(
            qual, "atraso_maximo_frescor_segundos", "governanca.dimensoes_qualidade"
        ),
        base_legal_lgpd=obter_texto_obrigatorio(
            lgpd, "base_legal", "governanca.lgpd_retencao"
        ),
        licenciamento_rss=obter_texto_obrigatorio(
            lgpd, "licenciamento_rss", "governanca.lgpd_retencao"
        ),
        minimizacao_ativa=obter_booleano_obrigatorio(
            lgpd, "minimizacao_ativa", "governanca.lgpd_retencao"
        ),
        campos_proibidos_pii=obter_lista_textos(
            lgpd, "campos_proibidos_pii", "governanca.lgpd_retencao"
        ),
        dias_retencao_bronze=obter_inteiro_obrigatorio(
            lgpd, "dias_retencao_bronze", "governanca.lgpd_retencao"
        ),
        dias_retencao_silver=obter_inteiro_obrigatorio(
            lgpd, "dias_retencao_silver", "governanca.lgpd_retencao"
        ),
        dias_retencao_gold=obter_inteiro_obrigatorio(
            lgpd, "dias_retencao_gold", "governanca.lgpd_retencao"
        ),
        dias_retencao_quarentena=obter_inteiro_obrigatorio(
            lgpd, "dias_retencao_quarentena", "governanca.lgpd_retencao"
        ),
    )
