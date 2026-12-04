"""Gerenciador e validador dos 5 dashboards Apache Superset sobre Data Marts Trino."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, final

from enterprise_news.gestao_configuracao.configuracao_observabilidade import (
    ConfiguracaoObservabilidade,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroDashboardSuperset

COLUNAS_SENSIVEIS_PROIBIDAS: Final[frozenset[str]] = frozenset(
    {
        "cpf",
        "rg",
        "email_pessoal",
        "telefone_pessoal",
        "endereco_residencial",
        "password",
        "senha",
        "secret",
        "token",
        "api_key",
    }
)


@final
@dataclass(frozen=True)
class CardDashboardValidado:
    """Representa um dashboard/card Superset validado sobre seu Data Mart de origem."""

    slug: str
    titulo_dashboard: str
    mart_origem: str
    metrica_principal: str
    total_linhas: int
    sql_card: str
    navegavel: bool


@final
@dataclass(frozen=True)
class RelatorioDashboardsSuperset:
    """Relatório consolidado de validação dos 5 dashboards Superset."""

    url_base_superset: str
    papel_leitura_segura: str
    cards_validados: tuple[CardDashboardValidado, ...]
    todos_navegaveis: bool


@final
class GerenciadorDashboardsSuperset:
    """Valida queries, permissões, cards e ausência de dados sensíveis nos 5 dashboards."""

    def __init__(self, configuracao_observabilidade: ConfiguracaoObservabilidade) -> None:
        self._config = configuracao_observabilidade

    def validar_e_construir_dashboards(
        self,
        resultados_marts: Mapping[str, Sequence[Mapping[str, object]]],
    ) -> RelatorioDashboardsSuperset:
        """Valida os 5 dashboards Superset contra os resultados dos Data Marts Gold."""
        cards: list[CardDashboardValidado] = []

        for definicao in self._config.dashboards:
            chave_consulta = self._resolver_chave_mart(
                definicao.mart_origem, resultados_marts
            )
            linhas = resultados_marts.get(chave_consulta)
            if linhas is None:
                raise ErroDashboardSuperset(
                    f"Data Mart '{definicao.mart_origem}' ausente para o dashboard "
                    f"'{definicao.titulo}'."
                )

            if self._config.ocultar_colunas_sensiveis:
                self._validar_ausencia_colunas_sensiveis(definicao.titulo, linhas)

            navegavel = (
                len(linhas) > 0
                and definicao.metrica_principal in linhas[0]
                and "SELECT" in definicao.sql_card.upper()
            )
            cards.append(
                CardDashboardValidado(
                    slug=definicao.slug,
                    titulo_dashboard=definicao.titulo,
                    mart_origem=definicao.mart_origem,
                    metrica_principal=definicao.metrica_principal,
                    total_linhas=len(linhas),
                    sql_card=definicao.sql_card,
                    navegavel=navegavel,
                )
            )

        todos_navegaveis = len(cards) == 5 and all(card.navegavel for card in cards)
        return RelatorioDashboardsSuperset(
            url_base_superset=self._config.url_base_superset,
            papel_leitura_segura=self._config.papel_leitura_segura,
            cards_validados=tuple(cards),
            todos_navegaveis=todos_navegaveis,
        )

    @staticmethod
    def _resolver_chave_mart(
        mart_origem: str,
        resultados_marts: Mapping[str, Sequence[Mapping[str, object]]],
    ) -> str:
        if mart_origem in resultados_marts:
            return mart_origem
        sem_prefixo = mart_origem.removeprefix("mart_")
        if sem_prefixo in resultados_marts:
            return sem_prefixo
        return mart_origem

    @staticmethod
    def _validar_ausencia_colunas_sensiveis(
        titulo_dashboard: str,
        linhas: Sequence[Mapping[str, object]],
    ) -> None:
        sensiveis_encontradas: set[str] = set()
        for linha in linhas:
            for coluna in linha:
                if str(coluna).strip().lower() in COLUNAS_SENSIVEIS_PROIBIDAS:
                    sensiveis_encontradas.add(str(coluna).strip().lower())

        if sensiveis_encontradas:
            lista = ", ".join(sorted(sensiveis_encontradas))
            raise ErroDashboardSuperset(
                f"Dashboard '{titulo_dashboard}' bloqueado por exposição de colunas "
                f"sensíveis: {lista}."
            )
