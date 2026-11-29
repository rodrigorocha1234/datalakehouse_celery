"""Executor analítico SQL (Trino / SQLite) para modelos dbt, testes de contrato e EXPLAIN."""

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import final

from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.configuracao_sql import ConfiguracaoCamadaSql
from enterprise_news.gestao_configuracao.validadores_yaml import (
    garantir_mapa,
    garantir_sequencia,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroContratoDbt
from enterprise_news.transformacao_medallion.schemas_medallion import RegistroNoticiaSilver
from enterprise_news.transformacao_medallion.transformador_gold import (
    ResultadoTransformacaoGold,
)


@final
@dataclass(frozen=True)
class ResultadoTesteDbt:
    """Resultado auditável da execução de um teste de contrato dbt."""

    nome_modelo: str
    nome_coluna: str
    tipo_teste: str
    linhas_violadas: int
    aprovado: bool


@final
@dataclass(frozen=True)
class PlanoExplicacaoSql:
    """Plano de execução EXPLAIN QUERY PLAN de uma consulta analítica SQL."""

    nome_consulta: str
    sql_executado: str
    passos_plano: tuple[str, ...]


@final
@dataclass(frozen=True)
class RelatorioExecucaoDbtSql:
    """Relatório consolidado de materialização dos modelos dbt, testes e planos EXPLAIN."""

    modelos_materializados: tuple[str, ...]
    resultados_testes: tuple[ResultadoTesteDbt, ...]
    planos_explain: tuple[PlanoExplicacaoSql, ...]
    resultados_consultas: Mapping[str, tuple[Mapping[str, object], ...]]


@final
class ExecutorDbtAnalitico:
    """Materializa staging/intermediate/marts dbt, executa testes de schema.yml e EXPLAIN."""

    def __init__(
        self,
        configuracao_sql: ConfiguracaoCamadaSql,
        diretorio_raiz: Path,
    ) -> None:
        self._config = configuracao_sql
        self._diretorio_raiz = diretorio_raiz.resolve()
        self._conexao = sqlite3.connect(":memory:")
        self._conexao.row_factory = sqlite3.Row

    def _carregar_tabelas_base(
        self,
        noticias_silver: Sequence[RegistroNoticiaSilver],
        resultado_gold: ResultadoTransformacaoGold,
    ) -> None:
        self._gravar_colecao_em_tabela("silver_noticias_limpas", noticias_silver)
        self._gravar_colecao_em_tabela("dim_source", resultado_gold.dim_source)
        self._gravar_colecao_em_tabela("dim_date", resultado_gold.dim_date)
        self._gravar_colecao_em_tabela("dim_category", resultado_gold.dim_category)
        self._gravar_colecao_em_tabela("dim_language", resultado_gold.dim_language)
        self._gravar_colecao_em_tabela("fact_news", resultado_gold.fact_news)
        self._gravar_colecao_em_tabela(
            "fact_feed_execution", resultado_gold.fact_feed_execution
        )
        self._gravar_colecao_em_tabela(
            "fact_data_quality", resultado_gold.fact_data_quality
        )

    def _gravar_colecao_em_tabela(
        self,
        nome_tabela: str,
        registros: Sequence[object],
    ) -> None:
        if not registros:
            return
        dicionarios: list[dict[str, object]] = []
        for item in registros:
            mapa = asdict(item)  # type: ignore[call-overload]
            for chave, valor in list(mapa.items()):
                if isinstance(valor, datetime):
                    mapa[chave] = valor.isoformat()
            dicionarios.append(mapa)

        colunas = list(dicionarios[0].keys())
        defs_colunas: list[str] = []
        for col in colunas:
            amostra = dicionarios[0][col]
            if isinstance(amostra, int) and not isinstance(amostra, bool):
                tipo_sql = "INTEGER"
            elif isinstance(amostra, float):
                tipo_sql = "DOUBLE"
            else:
                tipo_sql = "TEXT"
            defs_colunas.append(f"{col} {tipo_sql}")

        placeholders = ", ".join("?" for _ in colunas)
        nomes_cols = ", ".join(colunas)
        with self._conexao:
            self._conexao.execute(f"DROP TABLE IF EXISTS {nome_tabela}")
            self._conexao.execute(
                f"CREATE TABLE {nome_tabela} ({', '.join(defs_colunas)})"
            )
            for linha in dicionarios:
                valores = tuple(linha[c] for c in colunas)
                self._conexao.execute(
                    f"INSERT INTO {nome_tabela} ({nomes_cols}) VALUES ({placeholders})",
                    valores,
                )

    @staticmethod
    def _adaptar_sql_trino_para_motor_local(sql_trino: str) -> str:
        sql_limpo = sql_trino.replace("enl_silver.noticias_limpas.", "")
        return sql_limpo.replace("enl_gold.marts_analiticos.", "")

    def _materializar_modelos_dbt(self) -> tuple[str, ...]:
        pasta_dbt = (self._diretorio_raiz / self._config.diretorio_projeto_dbt).resolve()
        pasta_models = pasta_dbt / "models"

        ordem_execucao: tuple[tuple[str, str, bool], ...] = (
            ("staging", "stg_noticias_silver", False),
            ("staging", "stg_execucao_feeds", False),
            ("staging", "stg_qualidade_lotes", False),
            ("intermediate", "int_noticias_enriquecidas", False),
            ("intermediate", "int_metricas_fontes", False),
            ("marts", "mart_volume_diario", True),
            ("marts", "mart_desempenho_fontes", True),
            ("marts", "mart_distribuicao_categorias", True),
            ("marts", "mart_frescor_ingestao", True),
            ("marts", "mart_qualidade_dados", True),
        )

        materializados: list[str] = []
        with self._conexao:
            for camada, nome_modelo, como_tabela in ordem_execucao:
                caminho_sql = pasta_models / camada / f"{nome_modelo}.sql"
                sql_original = caminho_sql.read_text(encoding="utf-8")
                sql_executavel = self._adaptar_sql_trino_para_motor_local(sql_original)

                if como_tabela:
                    self._conexao.execute(f"DROP TABLE IF EXISTS {nome_modelo}")
                    self._conexao.execute(
                        f"CREATE TABLE {nome_modelo} AS {sql_executavel}"
                    )
                else:
                    self._conexao.execute(f"DROP VIEW IF EXISTS {nome_modelo}")
                    self._conexao.execute(
                        f"CREATE VIEW {nome_modelo} AS {sql_executavel}"
                    )
                materializados.append(nome_modelo)

        return tuple(materializados)

    def _executar_testes_schema_dbt(self) -> tuple[ResultadoTesteDbt, ...]:
        pasta_dbt = (self._diretorio_raiz / self._config.diretorio_projeto_dbt).resolve()
        caminho_schema = pasta_dbt / "models" / "schema.yml"
        raiz = CarregadorConfiguracao.carregar_mapa_yaml(caminho_schema)
        lista_modelos = garantir_sequencia(raiz.get("models"), "schema.yml:models")

        resultados: list[ResultadoTesteDbt] = []
        for item_modelo in lista_modelos:
            mapa_mod = garantir_mapa(item_modelo, "models[]")
            nome_modelo = str(mapa_mod.get("name", "")).strip()
            colunas = garantir_sequencia(
                mapa_mod.get("columns"), f"{nome_modelo}.columns"
            )

            for item_col in colunas:
                mapa_col = garantir_mapa(item_col, f"{nome_modelo}.column")
                nome_coluna = str(mapa_col.get("name", "")).strip()
                testes = garantir_sequencia(
                    mapa_col.get("tests", ()), f"{nome_modelo}.{nome_coluna}.tests"
                )

                for teste in testes:
                    res = self._avaliar_teste_individual(
                        nome_modelo=nome_modelo,
                        nome_coluna=nome_coluna,
                        definicao_teste=teste,
                    )
                    if not res.aprovado:
                        raise ErroContratoDbt(
                            f"Teste dbt '{res.tipo_teste}' falhou em "
                            f"'{nome_modelo}.{nome_coluna}' "
                            f"({res.linhas_violadas} violações)."
                        )
                    resultados.append(res)

        return tuple(resultados)

    def _avaliar_teste_individual(
        self,
        nome_modelo: str,
        nome_coluna: str,
        definicao_teste: object,
    ) -> ResultadoTesteDbt:
        if isinstance(definicao_teste, str):
            tipo = definicao_teste.strip()
            if tipo == "not_null":
                sql = (
                    f"SELECT COUNT(*) FROM {nome_modelo} "
                    f"WHERE {nome_coluna} IS NULL OR CAST({nome_coluna} AS TEXT) = ''"
                )
                violacoes = int(self._conexao.execute(sql).fetchone()[0])
                return ResultadoTesteDbt(
                    nome_modelo, nome_coluna, "not_null", violacoes, violacoes == 0
                )
            if tipo == "unique":
                sql = (
                    f"SELECT COUNT(*) FROM ("
                    f"SELECT {nome_coluna} FROM {nome_modelo} "
                    f"GROUP BY {nome_coluna} HAVING COUNT(*) > 1)"
                )
                violacoes = int(self._conexao.execute(sql).fetchone()[0])
                return ResultadoTesteDbt(
                    nome_modelo, nome_coluna, "unique", violacoes, violacoes == 0
                )

        if isinstance(definicao_teste, Mapping):
            if "relationships" in definicao_teste:
                cfg = garantir_mapa(
                    definicao_teste["relationships"], "relationships"
                )
                tabela_alvo = str(cfg["to"]).strip()
                campo_alvo = str(cfg["field"]).strip()
                sql = (
                    f"SELECT COUNT(*) FROM {nome_modelo} m "
                    f"LEFT JOIN {tabela_alvo} a ON m.{nome_coluna} = a.{campo_alvo} "
                    f"WHERE m.{nome_coluna} IS NOT NULL AND a.{campo_alvo} IS NULL"
                )
                violacoes = int(self._conexao.execute(sql).fetchone()[0])
                return ResultadoTesteDbt(
                    nome_modelo,
                    nome_coluna,
                    "relationships",
                    violacoes,
                    violacoes == 0,
                )

            if "accepted_values" in definicao_teste:
                cfg = garantir_mapa(
                    definicao_teste["accepted_values"], "accepted_values"
                )
                valores = garantir_sequencia(cfg["values"], "accepted_values.values")
                literais = ", ".join(f"'{str(v)}'" for v in valores)
                sql = (
                    f"SELECT COUNT(*) FROM {nome_modelo} "
                    f"WHERE {nome_coluna} NOT IN ({literais})"
                )
                violacoes = int(self._conexao.execute(sql).fetchone()[0])
                return ResultadoTesteDbt(
                    nome_modelo,
                    nome_coluna,
                    "accepted_values",
                    violacoes,
                    violacoes == 0,
                )

        raise ErroContratoDbt(
            f"Definição de teste dbt não reconhecida em '{nome_modelo}.{nome_coluna}'."
        )

    def _executar_consultas_e_explain(
        self,
    ) -> tuple[
        dict[str, tuple[Mapping[str, object], ...]],
        tuple[PlanoExplicacaoSql, ...],
    ]:
        consultas_sql: dict[str, str] = {
            "volume_diario": (
                "SELECT date_key, full_date_iso, total_news, distinct_sources, "
                "distinct_categories FROM mart_volume_diario ORDER BY date_key ASC"
            ),
            "desempenho_fontes": (
                "SELECT feed_id, total_batches, total_accepted_news, total_quarantined, "
                "total_deduplicated, acceptance_rate "
                "FROM mart_desempenho_fontes ORDER BY feed_id ASC"
            ),
            "distribuicao_categorias": (
                "SELECT category_name, total_news, percentage_share "
                "FROM mart_distribuicao_categorias ORDER BY total_news DESC, category_name ASC"
            ),
            "frescor_ingestao": (
                "SELECT feed_id, latest_published_at_utc, latest_collected_at_utc, "
                "avg_ingestion_lag_seconds, max_ingestion_lag_seconds "
                "FROM mart_frescor_ingestao ORDER BY feed_id ASC"
            ),
            "qualidade_dados": (
                "SELECT batch_id, pass_rate, total_valid_records, "
                "total_quarantined_records, quality_status "
                "FROM mart_qualidade_dados ORDER BY batch_id ASC"
            ),
        }

        resultados_consultas: dict[str, tuple[Mapping[str, object], ...]] = {}
        planos: list[PlanoExplicacaoSql] = []

        for nome_consulta, sql in consultas_sql.items():
            cursor_exp = self._conexao.execute(f"EXPLAIN QUERY PLAN {sql}")
            passos = tuple(str(linha["detail"]) for linha in cursor_exp.fetchall())
            planos.append(
                PlanoExplicacaoSql(
                    nome_consulta=nome_consulta,
                    sql_executado=sql,
                    passos_plano=passos,
                )
            )

            cursor_dados = self._conexao.execute(sql)
            linhas = tuple(dict(linha) for linha in cursor_dados.fetchall())
            resultados_consultas[nome_consulta] = linhas

        return resultados_consultas, tuple(planos)

    def executar_pipeline_dbt_completo(
        self,
        noticias_silver: Sequence[RegistroNoticiaSilver],
        resultado_gold: ResultadoTransformacaoGold,
    ) -> RelatorioExecucaoDbtSql:
        """Carrega dados Silver/Gold, materializa modelos dbt, roda testes e gera EXPLAIN."""
        self._carregar_tabelas_base(noticias_silver, resultado_gold)
        modelos = self._materializar_modelos_dbt()
        testes = self._executar_testes_schema_dbt()
        resultados_sql, planos_explain = self._executar_consultas_e_explain()

        return RelatorioExecucaoDbtSql(
            modelos_materializados=modelos,
            resultados_testes=testes,
            planos_explain=planos_explain,
            resultados_consultas=resultados_sql,
        )
