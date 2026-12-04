"""Avaliador das 4 dimensões de qualidade (governança) e auditoria de conformidade LGPD."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.configuracao_governanca import (
    ConfiguracaoGovernanca,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroConformidadeLgpd,
    ErroQualidadeDados,
)
from enterprise_news.transformacao_medallion.schemas_medallion import NoticiaSilver


@final
@dataclass(frozen=True)
class MetricasQualidadeGovernanca:
    """Medição consolidada das 4 dimensões de qualidade de dados para governança."""

    indice_completude: float
    indice_validade: float
    indice_unicidade: float
    atraso_medio_frescor_segundos: float
    aprovado_governanca: bool


@final
@dataclass(frozen=True)
class RelatorioConformidadeLgpd:
    """Resultado auditável da verificação de minimização PII e retenção LGPD."""

    base_legal: str
    licenciamento_rss: str
    minimizacao_conformidade: bool
    violacoes_pii_detectadas: int
    campos_pii_encontrados: tuple[str, ...]
    retencao_dias_por_camada: dict[str, int]


@final
class AvaliadorGovernancaQualidadeLgpd:
    """Mede completude, validade, unicidade, frescor e audita conformidade LGPD."""

    def __init__(self, configuracao_governanca: ConfiguracaoGovernanca) -> None:
        self._config = configuracao_governanca

    def medir_dimensoes_qualidade(
        self,
        noticias_silver: Sequence[NoticiaSilver],
        total_quarentena_lote: int = 0,
    ) -> MetricasQualidadeGovernanca:
        """Mede as 4 dimensões de qualidade e bloqueia se algum limiar for violado."""
        total_validos = len(noticias_silver)
        total_lote = total_validos + max(0, total_quarentena_lote)

        if total_validos == 0:
            completude = 0.0
            unicidade = 0.0
            frescor_medio = 0.0
        else:
            completos = sum(
                1
                for item in noticias_silver
                if item.dedup_hash.strip()
                and item.title.strip()
                and item.canonical_url.strip()
                and item.primary_category.strip()
            )
            completude = round(completos / total_validos, 4)

            hashes_unicos = {item.dedup_hash for item in noticias_silver}
            unicidade = round(len(hashes_unicos) / total_validos, 4)

            atrasos = [
                max(0.0, (item.collected_at_utc - item.published_at_utc).total_seconds())
                for item in noticias_silver
            ]
            frescor_medio = round(sum(atrasos) / total_validos, 2)

        validade = round(total_validos / total_lote, 4) if total_lote > 0 else 0.0

        violacoes: list[str] = []
        if completude < self._config.limiar_minimo_completude:
            violacoes.append(
                f"completude={completude:.2%} < {self._config.limiar_minimo_completude:.2%}"
            )
        if validade < self._config.limiar_minimo_validade:
            violacoes.append(
                f"validade={validade:.2%} < {self._config.limiar_minimo_validade:.2%}"
            )
        if unicidade < self._config.limiar_minimo_unicidade:
            violacoes.append(
                f"unicidade={unicidade:.2%} < {self._config.limiar_minimo_unicidade:.2%}"
            )
        if frescor_medio > self._config.atraso_maximo_frescor_segundos:
            violacoes.append(
                f"frescor={frescor_medio:.1f}s > "
                f"{self._config.atraso_maximo_frescor_segundos:.1f}s"
            )

        if violacoes:
            raise ErroQualidadeDados(
                "Dimensões de qualidade reprovadas pela governança: "
                + "; ".join(violacoes)
            )

        return MetricasQualidadeGovernanca(
            indice_completude=completude,
            indice_validade=validade,
            indice_unicidade=unicidade,
            atraso_medio_frescor_segundos=frescor_medio,
            aprovado_governanca=True,
        )

    def auditar_conformidade_lgpd(
        self,
        registros: Sequence[Mapping[str, object]],
    ) -> RelatorioConformidadeLgpd:
        """Audita minimização de dados PII e retorna mapa de retenção por camada."""
        campos_proibidos = {campo.lower() for campo in self._config.campos_proibidos_pii}
        encontrados: set[str] = set()
        violacoes = 0

        for registro in registros:
            for chave in registro:
                chave_norm = str(chave).strip().lower()
                if chave_norm in campos_proibidos:
                    encontrados.add(chave_norm)
                    violacoes += 1

        if violacoes > 0 and self._config.minimizacao_ativa:
            lista = ", ".join(sorted(encontrados))
            raise ErroConformidadeLgpd(
                f"Violação de minimização LGPD: campos PII proibidos detectados ({lista})."
            )

        return RelatorioConformidadeLgpd(
            base_legal=self._config.base_legal_lgpd,
            licenciamento_rss=self._config.licenciamento_rss,
            minimizacao_conformidade=(violacoes == 0),
            violacoes_pii_detectadas=violacoes,
            campos_pii_encontrados=tuple(sorted(encontrados)),
            retencao_dias_por_camada={
                "bronze": self._config.dias_retencao_bronze,
                "silver": self._config.dias_retencao_silver,
                "gold": self._config.dias_retencao_gold,
                "quarentena": self._config.dias_retencao_quarentena,
            },
        )
