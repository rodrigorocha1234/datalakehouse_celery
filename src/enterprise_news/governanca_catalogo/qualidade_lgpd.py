"""Avaliação das 4 dimensões de qualidade (completude, validade, unicidade, frescor) e LGPD."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.configuracao_governanca import ConfiguracaoGovernanca
from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroConformidadeLgpd,
    ErroQualidadeDados,
)
from enterprise_news.transformacao_medallion.schemas_medallion import RegistroNoticiaSilver


@final
@dataclass(frozen=True)
class MetricasDimensoesQualidade:
    """Indicadores quantitativos das 4 dimensões de qualidade publicadas no OpenMetadata."""

    indice_completude: float
    indice_validade: float
    indice_unicidade: float
    atraso_medio_frescor_segundos: float
    aprovado_governanca: bool


@final
@dataclass(frozen=True)
class RelatorioAuditoriaLgpd:
    """Resultado da auditoria de minimização de PII, licenciamento RSS e retenção LGPD."""

    total_registros_auditados: int
    violacoes_pii_detectadas: int
    minimizacao_conformidade: bool
    retencao_dias_por_camada: Mapping[str, int]
    base_legal_aplicada: str


@final
class AvaliadorGovernancaQualidadeLgpd:
    """Mede completude, validade, unicidade e freshness e audita conformidade LGPD."""

    def __init__(self, configuracao_governanca: ConfiguracaoGovernanca) -> None:
        self._config = configuracao_governanca

    def medir_dimensoes_qualidade(
        self,
        noticias_silver: Sequence[RegistroNoticiaSilver],
        total_quarentena_lote: int = 0,
    ) -> MetricasDimensoesQualidade:
        """Calcula completude, validade, unicidade e frescor e valida contra os limiares."""
        if not noticias_silver:
            raise ErroQualidadeDados(
                "Não é possível medir dimensões de qualidade sobre conjunto Silver vazio."
            )

        total_silver = len(noticias_silver)

        # 1. Completude: presença não vazia de campos essenciais
        campos_preenchidos = sum(
            1
            for n in noticias_silver
            if n.dedup_hash.strip()
            and n.title.strip()
            and n.canonical_url.strip()
            and n.primary_category.strip()
        )
        completude = round(campos_preenchidos / total_silver, 4)

        # 2. Validade: proporção de registros aceitos frente ao total avaliado
        total_avaliado = total_silver + max(0, total_quarentena_lote)
        validade = round(total_silver / total_avaliado, 4)

        # 3. Unicidade: proporção de dedup_hash distintos na camada Silver
        hashes_distintos = len({n.dedup_hash for n in noticias_silver})
        unicidade = round(hashes_distintos / total_silver, 4)

        # 4. Freshness (Frescor): atraso médio em segundos entre publicação e coleta
        atrasos = [
            max(0.0, (n.collected_at_utc - n.published_at_utc).total_seconds())
            for n in noticias_silver
        ]
        frescor_medio = round(sum(atrasos) / total_silver, 3)

        aprovado = (
            completude >= self._config.limiar_minimo_completude
            and validade >= self._config.limiar_minimo_validade
            and unicidade >= self._config.limiar_minimo_unicidade
            and frescor_medio <= self._config.atraso_maximo_frescor_segundos
        )

        if not aprovado:
            raise ErroQualidadeDados(
                f"Dimensões de qualidade reprovadas pela governança: "
                f"completude={completude}, validade={validade}, "
                f"unicidade={unicidade}, frescor={frescor_medio}s."
            )

        return MetricasDimensoesQualidade(
            indice_completude=completude,
            indice_validade=validade,
            indice_unicidade=unicidade,
            atraso_medio_frescor_segundos=frescor_medio,
            aprovado_governanca=True,
        )

    def auditar_conformidade_lgpd(
        self,
        registros_brutos_ou_silver: Sequence[Mapping[str, object]],
    ) -> RelatorioAuditoriaLgpd:
        """Verifica ausência de campos PII proibidos e valida política de retenção LGPD."""
        pol = self._config.politica_lgpd
        proibidos = {campo.lower() for campo in pol.campos_proibidos_pii}
        violacoes = 0

        for registro in registros_brutos_ou_silver:
            chaves_presentes = {str(k).lower() for k in registro}
            intersecao = chaves_presentes & proibidos
            if intersecao:
                violacoes += len(intersecao)

        if violacoes > 0:
            raise ErroConformidadeLgpd(
                f"Violação de minimização LGPD detectada: {violacoes} ocorrências de "
                "campos pessoais sensíveis/PII proibidos no dataset."
            )

        retencao = {
            "bronze": pol.dias_retencao_bronze,
            "silver": pol.dias_retencao_silver,
            "gold": pol.dias_retencao_gold,
            "quarentena": pol.dias_retencao_quarentena,
        }

        return RelatorioAuditoriaLgpd(
            total_registros_auditados=len(registros_brutos_ou_silver),
            violacoes_pii_detectadas=0,
            minimizacao_conformidade=pol.minimizacao_ativa,
            retencao_dias_por_camada=retencao,
            base_legal_aplicada=pol.base_legal,
        )
