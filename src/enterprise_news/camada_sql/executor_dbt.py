"""Executor analítico dos modelos dbt Core, testes de contrato schema.yml e planos EXPLAIN."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, final

from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.configuracao_sql import ConfiguracaoSql
from enterprise_news.gestao_configuracao.validadores_yaml import (
    MapaYaml,
    obter_lista_mapas,
    obter_texto_obrigatorio,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroContratoDbt
from enterprise_news.transformacao_medallion.schemas_medallion import NoticiaSilver
from enterprise_news.transformacao_medallion.transformador_gold import (
    ResultadoTransformacaoGold,
)

MAPA_CONSULTAS_MARTS: Final[dict[str, str]] = {
    "volume_diario": "mart_volume_diario",
    "desempenho_fontes": "mart_desempenho_fontes",
    "distribuicao_categorias": "mart_distribuicao_categorias",
    "frescor_ingestao": "mart_frescor_ingestao",
    "qualidade_dados": "mart_qualidade_dados",
}


@final
@dataclass(frozen=True)
class ResultadoTesteDbt:
    """Resultado da execução de um teste de contrato dbt (`schema.yml`)."""

    modelo: str
    coluna: str
    tipo_teste: str
    aprovado: bool
    registros_violados: int


@final
@dataclass(frozen=True)
class PlanoExplainConsulta:
    """Plano de execução EXPLAIN obtido para uma consulta analítica sobre um Data Mart."""

    nome_consulta: str
    tabela_mart: str
    passos_plano: tuple[str, ...]


@final
@dataclass(frozen=True)
class RelatorioExecucaoDbt:
    """Relatório completo da execução dbt: modelos, testes, consultas e EXPLAIN."""

    modelos_materializados: tuple[str, ...]
    resultados_testes: tuple[ResultadoTesteDbt, ...]
    planos_explain: tuple[PlanoExplainConsulta, ...]
    resultados_consultas: dict[str, tuple[dict[str, object], ...]]


@final
class ExecutorDbtAnalitico:
    """Materializa modelos SQL dbt, executa testes de contrato e planos EXPLAIN."""

    def __init__(self, configuracao_sql: ConfiguracaoSql, diretorio_raiz: Path) -> None:
        self._config = configuracao_sql
        self._diretorio_raiz = diretorio_raiz.resolve()
        self._diretorio_dbt = (
            self._diretorio_raiz / configuracao_sql.diretorio_projeto_dbt
        ).resolve()

    def executar_pipeline_dbt_completo(
        self,
        noticias_silver: Sequence[NoticiaSilver],
        resultado_gold: ResultadoTransformacaoGold,
    ) -> RelatorioExecucaoDbt:
        """Executa os 10 modelos dbt, valida os 4 tipos de testes e coleta 5 planos EXPLAIN."""
        conexao = sqlite3.connect(":memory:")
        conexao.row_factory = sqlite3.Row
        try:
            self._carregar_tabelas_base(conexao, noticias_silver, resultado_gold)
            modelos_materializados = self._materializar_modelos_dbt(conexao)
            resultados_testes = self._executar_testes_schema_yml(conexao)

            falhas = [teste for teste in resultados_testes if not teste.aprovado]
            if falhas:
                primeira = falhas[0]
                raise ErroContratoDbt(
                    f"Falha no teste dbt '{primeira.tipo_teste}' em "
                    f"{primeira.modelo}.{primeira.coluna}: "
                    f"{primeira.registros_violados} registro(s) violado(s)."
                )

            planos_explain, resultados_consultas = self._executar_consultas_e_explain(
                conexao
            )
            return RelatorioExecucaoDbt(
                modelos_materializados=modelos_materializados,
                resultados_testes=resultados_testes,
                planos_explain=planos_explain,
                resultados_consultas=resultados_consultas,
            )
        finally:
            conexao.close()

    def _carregar_tabelas_base(
        self,
        conexao: sqlite3.Connection,
        noticias_silver: Sequence[NoticiaSilver],
        resultado_gold: ResultadoTransformacaoGold,
    ) -> None:
        with conexao:
            conexao.executescript(
                """
                CREATE TABLE silver_noticias_limpas (
                    dedup_hash TEXT,
                    batch_id TEXT,
                    feed_id TEXT,
                    guid TEXT,
                    title TEXT,
                    canonical_url TEXT,
                    summary TEXT,
                    primary_category TEXT,
                    language_code TEXT,
                    published_at_utc TEXT,
                    collected_at_utc TEXT,
                    processed_at_utc TEXT
                );
                CREATE TABLE dim_source (
                    source_key TEXT,
                    feed_id TEXT,
                    source_domain TEXT
                );
                CREATE TABLE dim_date (
                    date_key INTEGER,
                    full_date_iso TEXT,
                    ano INTEGER,
                    mes INTEGER,
                    dia INTEGER
                );
                CREATE TABLE dim_category (
                    category_key TEXT,
                    category_name TEXT
                );
                CREATE TABLE dim_language (
                    language_key TEXT,
                    language_code TEXT
                );
                CREATE TABLE fact_news (
                    news_key TEXT,
                    source_key TEXT,
                    date_key INTEGER,
                    category_key TEXT,
                    language_key TEXT,
                    batch_id TEXT,
                    title TEXT,
                    canonical_url TEXT,
                    published_at_utc TEXT,
                    collected_at_utc TEXT,
                    ingestion_lag_seconds REAL
                );
                CREATE TABLE fact_feed_execution (
                    execution_key TEXT,
                    source_key TEXT,
                    date_key INTEGER,
                    batch_id TEXT,
                    records_read_bronze INTEGER,
                    records_accepted_silver INTEGER,
                    records_Deduplicated INTEGER,
                    records_quarantined INTEGER,
                    executed_at_utc TEXT
                );
                CREATE TABLE fact_data_quality (
                    quality_run_key TEXT,
                    batch_id TEXT,
                    date_key INTEGER,
                    total_expectations INTEGER,
                    passed_expectations INTEGER,
                    failed_expectations INTEGER,
                    pass_rate REAL,
                    evaluated_at_utc TEXT
                );
                """
            )

            conexao.executemany(
                """
                INSERT INTO silver_noticias_limpas VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        item.dedup_hash,
                        item.batch_id,
                        item.feed_id,
                        item.guid,
                        item.title,
                        item.canonical_url,
                        item.summary,
                        item.primary_category,
                        item.language_code,
                        item.published_at_utc.isoformat(),
                        item.collected_at_utc.isoformat(),
                        item.processed_at_utc.isoformat(),
                    )
                    for item in noticias_silver
                ],
            )

            conexao.executemany(
                "INSERT INTO dim_source VALUES (?, ?, ?)",
                [
                    (src.source_key, src.feed_id, "g1.globo.com")
                    for src in resultado_gold.dim_source
                ],
            )
            conexao.executemany(
                "INSERT INTO dim_date VALUES (?, ?, ?, ?, ?)",
                [
                    (dt.date_key, dt.data_iso, dt.ano, dt.mes, dt.dia)
                    for dt in resultado_gold.dim_date
                ],
            )
            conexao.executemany(
                "INSERT INTO dim_category VALUES (?, ?)",
                [
                    (cat.category_key, cat.category_name)
                    for cat in resultado_gold.dim_category
                ],
            )
            conexao.executemany(
                "INSERT INTO dim_language VALUES (?, ?)",
                [
                    (lang.language_key, lang.language_code)
                    for lang in resultado_gold.dim_language
                ],
            )

            mapa_noticias = {item.dedup_hash: item for item in noticias_silver}
            conexao.executemany(
                "INSERT INTO fact_news VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        fn.news_key,
                        fn.source_key,
                        fn.date_key,
                        fn.category_key,
                        fn.language_key,
                        fn.batch_id,
                        mapa_noticias[fn.dedup_hash].title
                        if fn.dedup_hash in mapa_noticias
                        else "",
                        mapa_noticias[fn.dedup_hash].canonical_url
                        if fn.dedup_hash in mapa_noticias
                        else "",
                        fn.published_at_utc.isoformat(),
                        fn.collected_at_utc.isoformat(),
                        fn.latencia_ingestao_segundos,
                    )
                    for fn in resultado_gold.fact_news
                ],
            )

            primeira_source_key = (
                resultado_gold.dim_source[0].source_key
                if resultado_gold.dim_source
                else "src_default"
            )
            primeira_date_key = (
                resultado_gold.dim_date[0].date_key if resultado_gold.dim_date else 20260101
            )

            conexao.executemany(
                "INSERT INTO fact_feed_execution VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        f"exec_{indice}_{fe.batch_id}",
                        primeira_source_key,
                        primeira_date_key,
                        fe.batch_id,
                        fe.registros_lidos,
                        fe.registros_aceitos,
                        fe.registros_deduplicados,
                        fe.registros_quarentenados,
                        fe.processado_em_utc.isoformat(),
                    )
                    for indice, fe in enumerate(resultado_gold.fact_feed_execution)
                ],
            )

            conexao.executemany(
                "INSERT INTO fact_data_quality VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        f"qual_{indice}_{fq.batch_id}",
                        fq.batch_id,
                        primeira_date_key,
                        fq.total_avaliados,
                        fq.total_aprovados,
                        max(0, fq.total_avaliados - fq.total_aprovados),
                        fq.taxa_aprovacao,
                        fq.avaliado_em_utc.isoformat(),
                    )
                    for indice, fq in enumerate(resultado_gold.fact_data_quality)
                ],
            )

    def _materializar_modelos_dbt(
        self,
        conexao: sqlite3.Connection,
    ) -> tuple[str, ...]:
        pasta_modelos = self._diretorio_dbt / "models"
        prefixo_silver = f"{self._config.catalogo_silver}.{self._config.schema_silver}."
        prefixo_gold = f"{self._config.catalogo_gold}.{self._config.schema_gold}."

        materializados: list[str] = []
        for camada in self._config.camadas_modelos_dbt:
            pasta_camada = pasta_modelos / camada
            if not pasta_camada.exists():
                raise ErroContratoDbt(
                    f"Diretório da camada dbt '{camada}' não encontrado em '{pasta_camada}'."
                )
            for arquivo_sql in sorted(pasta_camada.glob("*.sql")):
                nome_modelo = arquivo_sql.stem
                sql_bruto = arquivo_sql.read_text(encoding="utf-8")
                sql_local = sql_bruto.replace(prefixo_silver, "").replace(
                    prefixo_gold, ""
                )
                with conexao:
                    conexao.execute(f"CREATE TABLE {nome_modelo} AS {sql_local}")
                materializados.append(nome_modelo)

        ausentes = sorted(
            set(self._config.modelos_obrigatorios_dbt) - set(materializados)
        )
        if ausentes:
            raise ErroContratoDbt(
                f"Modelos dbt obrigatórios não materializados: {', '.join(ausentes)}."
            )
        return tuple(materializados)

    def _executar_testes_schema_yml(
        self,
        conexao: sqlite3.Connection,
    ) -> tuple[ResultadoTesteDbt, ...]:
        caminho_schema = self._diretorio_dbt / "models" / "schema.yml"
        documento = CarregadorConfiguracao.carregar_mapa_yaml(caminho_schema)
        modelos = obter_lista_mapas(documento, "models", "schema.yml")

        resultados: list[ResultadoTesteDbt] = []
        for modelo_mapa in modelos:
            nome_modelo = obter_texto_obrigatorio(modelo_mapa, "name", "models")
            colunas = obter_lista_mapas(modelo_mapa, "columns", nome_modelo)
            for coluna_mapa in colunas:
                nome_coluna = obter_texto_obrigatorio(
                    coluna_mapa, "name", f"{nome_modelo}.columns"
                )
                testes_brutos = coluna_mapa.get("tests")
                if not isinstance(testes_brutos, list):
                    continue
                for especificacao in testes_brutos:
                    if isinstance(especificacao, str):
                        resultados.append(
                            self._executar_teste_simples(
                                conexao, nome_modelo, nome_coluna, especificacao
                            )
                        )
                    elif isinstance(especificacao, dict):
                        resultados.extend(
                            self._executar_testes_parametrizados(
                                conexao, nome_modelo, nome_coluna, especificacao
                            )
                        )
        return tuple(resultados)

    @staticmethod
    def _executar_teste_simples(
        conexao: sqlite3.Connection,
        modelo: str,
        coluna: str,
        tipo_teste: str,
    ) -> ResultadoTesteDbt:
        if tipo_teste == "not_null":
            cursor = conexao.execute(
                f"SELECT COUNT(*) FROM {modelo} WHERE {coluna} IS NULL"
            )
            violacoes = int(cursor.fetchone()[0])
            return ResultadoTesteDbt(
                modelo=modelo,
                coluna=coluna,
                tipo_teste="not_null",
                aprovado=(violacoes == 0),
                registros_violados=violacoes,
            )

        if tipo_teste == "unique":
            cursor = conexao.execute(
                f"""
                SELECT COUNT(*) FROM (
                    SELECT {coluna}
                    FROM {modelo}
                    GROUP BY {coluna}
                    HAVING COUNT(*) > 1
                )
                """
            )
            violacoes = int(cursor.fetchone()[0])
            return ResultadoTesteDbt(
                modelo=modelo,
                coluna=coluna,
                tipo_teste="unique",
                aprovado=(violacoes == 0),
                registros_violados=violacoes,
            )

        raise ErroContratoDbt(f"Tipo de teste dbt simples não suportado: '{tipo_teste}'.")

    @staticmethod
    def _executar_testes_parametrizados(
        conexao: sqlite3.Connection,
        modelo: str,
        coluna: str,
        especificacao: MapaYaml,
    ) -> list[ResultadoTesteDbt]:
        resultados: list[ResultadoTesteDbt] = []
        for tipo_teste, parametros in especificacao.items():
            if not isinstance(parametros, dict):
                continue

            if tipo_teste == "accepted_values":
                valores_brutos = parametros.get("values")
                if not isinstance(valores_brutos, list):
                    raise ErroContratoDbt(
                        f"accepted_values inválido em {modelo}.{coluna}."
                    )
                placeholders = ", ".join("?" for _ in valores_brutos)
                cursor = conexao.execute(
                    f"SELECT COUNT(*) FROM {modelo} "
                    f"WHERE {coluna} IS NOT NULL AND {coluna} NOT IN ({placeholders})",
                    [str(v) for v in valores_brutos],
                )
                violacoes = int(cursor.fetchone()[0])
                resultados.append(
                    ResultadoTesteDbt(
                        modelo=modelo,
                        coluna=coluna,
                        tipo_teste="accepted_values",
                        aprovado=(violacoes == 0),
                        registros_violados=violacoes,
                    )
                )
            elif tipo_teste == "relationships":
                tabela_destino = str(parametros.get("to", "")).strip()
                campo_destino = str(parametros.get("field", "")).strip()
                cursor = conexao.execute(
                    f"""
                    SELECT COUNT(*) FROM {modelo} origem
                    LEFT JOIN {tabela_destino} destino
                        ON origem.{coluna} = destino.{campo_destino}
                    WHERE origem.{coluna} IS NOT NULL
                      AND destino.{campo_destino} IS NULL
                    """
                )
                violacoes = int(cursor.fetchone()[0])
                resultados.append(
                    ResultadoTesteDbt(
                        modelo=modelo,
                        coluna=coluna,
                        tipo_teste="relationships",
                        aprovado=(violacoes == 0),
                        registros_violados=violacoes,
                    )
                )
        return resultados

    def _executar_consultas_e_explain(
        self,
        conexao: sqlite3.Connection,
    ) -> tuple[tuple[PlanoExplainConsulta, ...], dict[str, tuple[dict[str, object], ...]]]:
        planos: list[PlanoExplainConsulta] = []
        resultados_consultas: dict[str, tuple[dict[str, object], ...]] = {}

        for nome_consulta in self._config.consultas_analiticas:
            tabela_mart = MAPA_CONSULTAS_MARTS.get(nome_consulta)
            if tabela_mart is None:
                raise ErroContratoDbt(
                    f"Consulta analítica não mapeada para Data Mart: '{nome_consulta}'."
                )

            cursor_explain = conexao.execute(
                f"EXPLAIN QUERY PLAN SELECT * FROM {tabela_mart}"
            )
            passos = tuple(str(linha[3]) for linha in cursor_explain.fetchall())
            planos.append(
                PlanoExplainConsulta(
                    nome_consulta=nome_consulta,
                    tabela_mart=tabela_mart,
                    passos_plano=passos,
                )
            )

            cursor_dados = conexao.execute(f"SELECT * FROM {tabela_mart}")
            nomes_colunas = [
                str(desc[0]) for desc in (cursor_dados.description or ())
            ]
            linhas: list[dict[str, object]] = [
                dict(zip(nomes_colunas, tuple(registro), strict=True))
                for registro in cursor_dados.fetchall()
            ]
            resultados_consultas[nome_consulta] = tuple(linhas)

        return tuple(planos), resultados_consultas
