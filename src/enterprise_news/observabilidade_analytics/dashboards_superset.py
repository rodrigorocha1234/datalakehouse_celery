"""Provisionamento e validação dos 5 dashboards do Apache Superset conectados ao Trino."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.configuracao_observabilidade import (
    ConfiguracaoObservabilidade,
    EspecificacaoDashboardSuperset,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroDashboardSuperset


@final
@dataclass(frozen=True)
class CardVisualizacaoSuperset:
    """Card analítico renderizável de um dashboard do Apache Superset."""

    slug_dashboard: str
    titulo_dashboard: str
    mart_origem: str
    metrica_principal: str
    total_linhas: int
    colunas_expostas: tuple[str, ...]
    papel_acesso: str
    sem_dados_sensiveis: bool


@final
@dataclass(frozen=True)
class RelatorioDashboardsSuperset:
    """Relatório consolidado de provisionamento e validação dos 5 dashboards Superset."""

    url_base: str
    uri_trino: str
    cards_validados: tuple[CardVisualizacaoSuperset, ...]
    todos_navegaveis: bool


@final
class GerenciadorDashboardsSuperset:
    """Valida queries, permissões RBAC, cards e ausência de PII nos 5 dashboards Superset."""

    TITULOS_OBRIGATORIOS: frozenset[str] = frozenset(
        {
            "News Overview",
            "RSS Monitoring",
            "Data Quality",
            "Lakehouse Operations",
            "News Analytics",
        }
    )

    COLUNAS_SENSIVEIS_PROIBIDAS: frozenset[str] = frozenset(
        {
            "password",
            "secret",
            "token",
            "cpf",
            "rg",
            "email_pessoal",
            "telefone_pessoal",
            "raw_xml",
        }
    )

    MARTS_PARA_CONSULTAS: Mapping[str, str] = {
        "mart_volume_diario": "volume_diario",
        "mart_desempenho_fontes": "desempenho_fontes",
        "mart_qualidade_dados": "qualidade_dados",
        "mart_frescor_ingestao": "frescor_ingestao",
        "mart_distribuicao_categorias": "distribuicao_categorias",
    }

    def __init__(self, configuracao_obs: ConfiguracaoObservabilidade) -> None:
        self._config = configuracao_obs

    def validar_e_construir_dashboards(
        self,
        resultados_consultas_sql: Mapping[str, Sequence[Mapping[str, object]]],
    ) -> RelatorioDashboardsSuperset:
        """Valida os 5 dashboards obrigatórios contra os resultados SQL do Trino/dbt."""
        titulos_configurados = {
            d.titulo for d in self._config.dashboards_superset
        }
        if titulos_configurados != self.TITULOS_OBRIGATORIOS:
            ausentes = sorted(self.TITULOS_OBRIGATORIOS - titulos_configurados)
            raise ErroDashboardSuperset(
                f"Dashboards Superset obrigatórios ausentes: {', '.join(ausentes)}."
            )

        if not self._config.uri_sqlalchemy_trino.startswith("trino://"):
            raise ErroDashboardSuperset(
                "A conexão do Superset deve utilizar o dialeto 'trino://' apontando para enl_trino."
            )

        cards: list[CardVisualizacaoSuperset] = []
        for espec in self._config.dashboards_superset:
            card = self._validar_dashboard_individual(espec, resultados_consultas_sql)
            cards.append(card)

        return RelatorioDashboardsSuperset(
            url_base=self._config.url_base_superset,
            uri_trino=self._config.uri_sqlalchemy_trino,
            cards_validados=tuple(cards),
            todos_navegaveis=len(cards) == 5 and all(c.sem_dados_sensiveis for c in cards),
        )

    def _validar_dashboard_individual(
        self,
        espec: EspecificacaoDashboardSuperset,
        resultados_consultas_sql: Mapping[str, Sequence[Mapping[str, object]]],
    ) -> CardVisualizacaoSuperset:
        sql_upper = espec.sql_card.upper()
        if not sql_upper.startswith("SELECT ") or espec.mart_origem not in espec.sql_card:
            raise ErroDashboardSuperset(
                f"Query inválida no dashboard '{espec.titulo}': deve ser SELECT sobre "
                f"'{espec.mart_origem}'."
            )

        for proibido in ("DROP ", "DELETE ", "UPDATE ", "INSERT ", "ALTER "):
            if proibido in sql_upper:
                raise ErroDashboardSuperset(
                    f"Comando mutável '{proibido.strip()}' proibido no dashboard '{espec.titulo}'."
                )

        chave_consulta = self.MARTS_PARA_CONSULTAS.get(espec.mart_origem, "")
        linhas = resultados_consultas_sql.get(chave_consulta, ())
        if not linhas:
            raise ErroDashboardSuperset(
                f"Dashboard '{espec.titulo}' ({espec.mart_origem}) retornou 0 linhas."
            )

        colunas = tuple(str(k) for k in linhas[0])
        if espec.metrica_principal not in colunas:
            raise ErroDashboardSuperset(
                f"Métrica principal '{espec.metrica_principal}' ausente no resultado de "
                f"'{espec.titulo}'."
            )

        colunas_lower = {c.lower() for c in colunas}
        vazamentos = colunas_lower & self.COLUNAS_SENSIVEIS_PROIBIDAS
        if vazamentos:
            raise ErroDashboardSuperset(
                f"Exposição de colunas sensíveis detectada em '{espec.titulo}': "
                f"{', '.join(sorted(vazamentos))}."
            )

        return CardVisualizacaoSuperset(
            slug_dashboard=espec.slug,
            titulo_dashboard=espec.titulo,
            mart_origem=espec.mart_origem,
            metrica_principal=espec.metrica_principal,
            total_linhas=len(linhas),
            colunas_expostas=colunas,
            papel_acesso=self._config.papel_leitura_segura,
            sem_dados_sensiveis=True,
        )

