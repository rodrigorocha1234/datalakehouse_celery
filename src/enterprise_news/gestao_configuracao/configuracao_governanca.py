"""Modelos de configuração de governança, OpenMetadata, glossário, qualidade e LGPD."""

from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.validadores_yaml import (
    MapaYaml,
    extrair_booleano,
    extrair_inteiro_positivo,
    extrair_texto,
    garantir_mapa,
    garantir_sequencia,
    validar_url_http,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


def _extrair_tupla_textos(mapa: MapaYaml, campo: str, contexto: str) -> tuple[str, ...]:
    seq = garantir_sequencia(mapa.get(campo), f"{contexto}.{campo}")
    itens: list[str] = []
    for indice, valor in enumerate(seq):
        if not isinstance(valor, str) or not valor.strip():
            raise ErroValidacaoConfiguracao(
                f"Item '{contexto}.{campo}[{indice}]' deve ser texto não vazio."
            )
        itens.append(valor.strip())
    if not itens:
        raise ErroValidacaoConfiguracao(f"Lista '{contexto}.{campo}' não pode ser vazia.")
    return tuple(itens)


def _extrair_numero_flutuante_positivo(
    mapa: MapaYaml,
    campo: str,
    contexto: str,
) -> float:
    valor = mapa.get(campo)
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or float(valor) <= 0.0:
        raise ErroValidacaoConfiguracao(
            f"Campo '{campo}' em '{contexto}' deve ser número positivo."
        )
    return float(valor)


@final
@dataclass(frozen=True)
class TermoGlossarioNegocio:
    """Termo formal do glossário de governança e classificação LGPD."""

    identificador: str
    nome: str
    definicao: str
    owner: str
    classificacao_lgpd: str


@final
@dataclass(frozen=True)
class PoliticaLgpdGovernanca:
    """Política de base legal, licenciamento RSS, minimização e retenção LGPD."""

    base_legal: str
    licenciamento_rss: str
    minimizacao_ativa: bool
    campos_proibidos_pii: tuple[str, ...]
    dias_retencao_bronze: int
    dias_retencao_silver: int
    dias_retencao_gold: int
    dias_retencao_quarentena: int


@final
@dataclass(frozen=True)
class ConfiguracaoGovernanca:
    """Configuração tipada de governança e OpenMetadata carregada de YAML."""

    api_url_openmetadata: str
    servico_banco_operacional: str
    servico_storage_lakehouse: str
    servico_trino_analitico: str
    servico_pipeline_orquestracao: str
    owner_padrao: str
    dominio_governanca: str
    nome_glossario: str
    termos_glossario: tuple[TermoGlossarioNegocio, ...]
    ativos_obrigatorios: tuple[str, ...]
    limiar_minimo_completude: float
    limiar_minimo_validade: float
    limiar_minimo_unicidade: float
    atraso_maximo_frescor_segundos: float
    politica_lgpd: PoliticaLgpdGovernanca

    @classmethod
    def carregar_de_mapa(cls, raiz: MapaYaml) -> "ConfiguracaoGovernanca":
        """Constrói e valida ConfiguracaoGovernanca a partir do mapa YAML."""
        secao_gov = garantir_mapa(raiz.get("governanca"), "governanca")
        secao_om = garantir_mapa(
            secao_gov.get("openmetadata"), "governanca.openmetadata"
        )
        secao_glos = garantir_mapa(secao_gov.get("glossario"), "governanca.glossario")
        secao_qual = garantir_mapa(
            secao_gov.get("dimensoes_qualidade"), "governanca.dimensoes_qualidade"
        )
        secao_lgpd = garantir_mapa(
            secao_gov.get("lgpd_retencao"), "governanca.lgpd_retencao"
        )

        api_url = extrair_texto(secao_om, "api_url", "governanca.openmetadata")
        validar_url_http(api_url, "governanca.openmetadata.api_url")

        termos_brutos = garantir_sequencia(
            secao_glos.get("termos"), "governanca.glossario.termos"
        )
        termos: list[TermoGlossarioNegocio] = []
        for idx, item_t in enumerate(termos_brutos):
            ctx_t = f"governanca.glossario.termos[{idx}]"
            mapa_t = garantir_mapa(item_t, ctx_t)
            termos.append(
                TermoGlossarioNegocio(
                    identificador=extrair_texto(mapa_t, "id", ctx_t),
                    nome=extrair_texto(mapa_t, "nome", ctx_t),
                    definicao=extrair_texto(mapa_t, "definicao", ctx_t),
                    owner=extrair_texto(mapa_t, "owner", ctx_t),
                    classificacao_lgpd=extrair_texto(
                        mapa_t, "classificacao_lgpd", ctx_t
                    ),
                )
            )

        politica_lgpd = PoliticaLgpdGovernanca(
            base_legal=extrair_texto(
                secao_lgpd, "base_legal", "governanca.lgpd_retencao"
            ),
            licenciamento_rss=extrair_texto(
                secao_lgpd, "licenciamento_rss", "governanca.lgpd_retencao"
            ),
            minimizacao_ativa=extrair_booleano(
                secao_lgpd, "minimizacao_ativa", "governanca.lgpd_retencao"
            ),
            campos_proibidos_pii=_extrair_tupla_textos(
                secao_lgpd, "campos_proibidos_pii", "governanca.lgpd_retencao"
            ),
            dias_retencao_bronze=extrair_inteiro_positivo(
                secao_lgpd, "dias_retencao_bronze", "governanca.lgpd_retencao"
            ),
            dias_retencao_silver=extrair_inteiro_positivo(
                secao_lgpd, "dias_retencao_silver", "governanca.lgpd_retencao"
            ),
            dias_retencao_gold=extrair_inteiro_positivo(
                secao_lgpd, "dias_retencao_gold", "governanca.lgpd_retencao"
            ),
            dias_retencao_quarentena=extrair_inteiro_positivo(
                secao_lgpd, "dias_retencao_quarentena", "governanca.lgpd_retencao"
            ),
        )

        return cls(
            api_url_openmetadata=api_url,
            servico_banco_operacional=extrair_texto(
                secao_om, "servico_banco_operacional", "governanca.openmetadata"
            ),
            servico_storage_lakehouse=extrair_texto(
                secao_om, "servico_storage_lakehouse", "governanca.openmetadata"
            ),
            servico_trino_analitico=extrair_texto(
                secao_om, "servico_trino_analitico", "governanca.openmetadata"
            ),
            servico_pipeline_orquestracao=extrair_texto(
                secao_om, "servico_pipeline_orquestracao", "governanca.openmetadata"
            ),
            owner_padrao=extrair_texto(
                secao_om, "owner_padrao", "governanca.openmetadata"
            ),
            dominio_governanca=extrair_texto(
                secao_om, "dominio_governanca", "governanca.openmetadata"
            ),
            nome_glossario=extrair_texto(
                secao_glos, "nome_glossario", "governanca.glossario"
            ),
            termos_glossario=tuple(termos),
            ativos_obrigatorios=_extrair_tupla_textos(
                secao_gov, "ativos_obrigatorios", "governanca"
            ),
            limiar_minimo_completude=_extrair_numero_flutuante_positivo(
                secao_qual,
                "limiar_minimo_completude",
                "governanca.dimensoes_qualidade",
            ),
            limiar_minimo_validade=_extrair_numero_flutuante_positivo(
                secao_qual,
                "limiar_minimo_validade",
                "governanca.dimensoes_qualidade",
            ),
            limiar_minimo_unicidade=_extrair_numero_flutuante_positivo(
                secao_qual,
                "limiar_minimo_unicidade",
                "governanca.dimensoes_qualidade",
            ),
            atraso_maximo_frescor_segundos=_extrair_numero_flutuante_positivo(
                secao_qual,
                "atraso_maximo_frescor_segundos",
                "governanca.dimensoes_qualidade",
            ),
            politica_lgpd=politica_lgpd,
        )

