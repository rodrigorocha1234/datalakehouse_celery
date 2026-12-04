"""Avaliador de expectativas de qualidade (contrato Great Expectations) para lotes Silver."""

from dataclasses import dataclass
from typing import final


@final
@dataclass(frozen=True)
class ResultadoExpectativa:
    """Resultado individual de uma expectativa de qualidade aplicada ao lote."""

    regra: str
    coluna: str
    total_avaliados: int
    total_falhas: int
    sucesso: bool


@final
@dataclass(frozen=True)
class RelatorioQualidadeLote:
    """Relatório consolidado de qualidade de dados de um lote Silver."""

    id_lote: str
    total_avaliados: int
    total_aprovados: int
    taxa_aprovacao: float
    taxa_minima_exigida: float
    aprovado: bool
    expectativas: tuple[ResultadoExpectativa, ...]


@final
class AvaliadorQualidadeExpectativas:
    """Avalia a taxa de aprovação e expectativas configuradas para um lote Silver."""

    def __init__(
        self,
        taxa_minima_aprovacao: float,
        regras_ativas: tuple[str, ...],
    ) -> None:
        self._taxa_minima = taxa_minima_aprovacao
        self._regras_ativas = regras_ativas

    def avaliar_lote(
        self,
        *,
        id_lote: str,
        total_avaliados: int,
        total_aprovados: int,
        falhas_por_coluna: dict[str, int],
    ) -> RelatorioQualidadeLote:
        """Gera relatório consolidado de expectativas e decide aprovação do lote."""
        taxa = 1.0 if total_avaliados <= 0 else round(total_aprovados / total_avaliados, 4)

        resultados_expectativas: list[ResultadoExpectativa] = []
        for especificacao in self._regras_ativas:
            partes = especificacao.split(":", maxsplit=1)
            regra = partes[0]
            coluna = partes[1] if len(partes) > 1 else "geral"
            falhas = falhas_por_coluna.get(coluna, 0)
            resultados_expectativas.append(
                ResultadoExpectativa(
                    regra=regra,
                    coluna=coluna,
                    total_avaliados=total_avaliados,
                    total_falhas=falhas,
                    sucesso=(falhas == 0),
                )
            )

        aprovado = taxa >= self._taxa_minima
        return RelatorioQualidadeLote(
            id_lote=id_lote,
            total_avaliados=total_avaliados,
            total_aprovados=total_aprovados,
            taxa_aprovacao=taxa,
            taxa_minima_exigida=self._taxa_minima,
            aprovado=aprovado,
            expectativas=tuple(resultados_expectativas),
        )
