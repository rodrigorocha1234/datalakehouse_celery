"""Testes automatizados da Etapa 5 — Trino, dbt Core, testes SQL e planos EXPLAIN."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from enterprise_news.armazenamento_bronze import ClienteObjectStorageMemoriaS3
from enterprise_news.camada_sql import (
    ExecutorDbtAnalitico,
    GerenciadorCatalogosTrino,
)
from enterprise_news.gestao_configuracao import (
    carregar_configuracao_medallion_padrao,
    carregar_configuracao_sql_padrao,
)
from enterprise_news.nucleo_dominio import ErroCatalogoTrino, ErroContratoDbt
from enterprise_news.transformacao_medallion import (
    TransformadorBronzeSilver,
    TransformadorSilverGold,
)

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


def _criar_lote_bronze_para_sql() -> list[dict[str, object]]:
    return [
        {
            "batch_id": "lote_sql_01",
            "feed_id": "g1_economia",
            "guid": "guid_sql_1",
            "title": "PIB cresce no trimestre e impulsiona investimentos",
            "link": "https://g1.globo.com/economia/pib-cresce.ghtml",
            "summary": "Resumo sobre crescimento do PIB.",
            "categories": ["Economia"],
            "published_at_utc": "2026-11-28T12:00:00+00:00",
            "collected_at_utc": "2026-11-28T12:01:30+00:00",
            "dedup_hash": "hash_sql_01",
        },
        {
            "batch_id": "lote_sql_01",
            "feed_id": "g1_tecnologia",
            "guid": "guid_sql_2",
            "title": "Inteligência artificial generativa avança no setor público",
            "link": "https://g1.globo.com/tecnologia/ia-setor-publico.ghtml",
            "summary": "Resumo sobre IA no setor público.",
            "categories": ["Tecnologia"],
            "published_at_utc": "2026-11-28T14:00:00+00:00",
            "collected_at_utc": "2026-11-28T14:00:45+00:00",
            "dedup_hash": "hash_sql_02",
        },
    ]


def test_validacao_catalogos_trino_e_geracao_ddl_parquet() -> None:
    config_sql = carregar_configuracao_sql_padrao(
        str(RAIZ_PROJETO / "config" / "camada_sql.yaml")
    )
    gerenciador = GerenciadorCatalogosTrino(config_sql, RAIZ_PROJETO)

    catalogos = gerenciador.validar_catalogos_isolados()
    nomes = {cat.nome_catalogo for cat in catalogos}
    assert nomes == {"enl_silver", "enl_gold"}

    for cat in catalogos:
        assert cat.endpoint_s3 == "http://enl_storage:9000"
        assert cat.formato_armazenamento == "PARQUET"

    ddls = gerenciador.gerar_ddl_tabelas_trino()
    assert "enl_silver.noticias_limpas.silver_noticias_limpas" in ddls
    assert "enl_gold.marts_analiticos.mart_volume_diario" in ddls
    assert "enl_gold.marts_analiticos.mart_qualidade_dados" in ddls

    # Simula catálogo ausente
    config_invalida = replace(
        config_sql,
        catalogos_obrigatorios=("enl_silver", "enl_inexistente"),
    )
    gerenciador_invalido = GerenciadorCatalogosTrino(config_invalida, RAIZ_PROJETO)
    with pytest.raises(ErroCatalogoTrino, match="ausente"):
        gerenciador_invalido.validar_catalogos_isolados()


def test_execucao_modelos_dbt_testes_contrato_e_explain_5_consultas() -> None:
    config_medallion = carregar_configuracao_medallion_padrao(
        str(RAIZ_PROJETO / "config" / "camadas_medallion.yaml")
    )
    config_sql = carregar_configuracao_sql_padrao(
        str(RAIZ_PROJETO / "config" / "camada_sql.yaml")
    )
    cliente_s3 = ClienteObjectStorageMemoriaS3()
    job_silver = TransformadorBronzeSilver(config_medallion, cliente_s3)
    job_gold = TransformadorSilverGold(config_medallion, cliente_s3)

    instante = datetime(2026, 11, 28, 15, 0, 0, tzinfo=UTC)
    res_silver = job_silver.transformar_registros_bronze(
        id_lote="lote_sql_01",
        registros_bronze=_criar_lote_bronze_para_sql(),
        momento_processamento_utc=instante,
    )
    res_gold = job_gold.processar_camada_gold(
        resultados_silver=(res_silver,),
        momento_execucao_utc=instante,
    )

    executor = ExecutorDbtAnalitico(config_sql, RAIZ_PROJETO)
    relatorio = executor.executar_pipeline_dbt_completo(
        noticias_silver=res_silver.noticias_silver,
        resultado_gold=res_gold,
    )

    # 10 modelos dbt materializados (3 staging + 2 intermediate + 5 marts)
    assert len(relatorio.modelos_materializados) == 10
    assert set(config_sql.modelos_obrigatorios_dbt) == set(
        relatorio.modelos_materializados
    )

    # Verifica que os 4 tipos de testes dbt (not_null, unique, relationships, accepted_values)
    tipos_executados = {t.tipo_teste for t in relatorio.resultados_testes}
    assert tipos_executados == {
        "not_null",
        "unique",
        "relationships",
        "accepted_values",
    }
    assert all(t.aprovado for t in relatorio.resultados_testes)

    # Verifica os planos EXPLAIN das 5 consultas analíticas
    assert len(relatorio.planos_explain) == 5
    for plano in relatorio.planos_explain:
        assert len(plano.passos_plano) >= 1

    # Verifica resultados reais das 5 consultas analíticas
    vol = relatorio.resultados_consultas["volume_diario"]
    assert len(vol) == 1
    assert vol[0]["total_news"] == 2
    assert vol[0]["distinct_sources"] == 2

    fontes = relatorio.resultados_consultas["desempenho_fontes"]
    assert len(fontes) >= 1
    assert fontes[0]["acceptance_rate"] == 1.0

    cats = relatorio.resultados_consultas["distribuicao_categorias"]
    assert len(cats) == 2
    assert sum(float(c["percentage_share"]) for c in cats) == 100.0  # type: ignore[arg-type]

    frescor = relatorio.resultados_consultas["frescor_ingestao"]
    assert len(frescor) == 2

    qualidade = relatorio.resultados_consultas["qualidade_dados"]
    assert len(qualidade) == 1
    assert qualidade[0]["quality_status"] == "SAUDAVEL"


def test_falha_teste_dbt_quando_violacao_de_contrato_injetada() -> None:
    config_medallion = carregar_configuracao_medallion_padrao(
        str(RAIZ_PROJETO / "config" / "camadas_medallion.yaml")
    )
    config_sql = carregar_configuracao_sql_padrao(
        str(RAIZ_PROJETO / "config" / "camada_sql.yaml")
    )
    cliente_s3 = ClienteObjectStorageMemoriaS3()
    job_silver = TransformadorBronzeSilver(config_medallion, cliente_s3)
    job_gold = TransformadorSilverGold(config_medallion, cliente_s3)

    instante = datetime(2026, 11, 28, 15, 0, 0, tzinfo=UTC)
    res_silver = job_silver.transformar_registros_bronze(
        id_lote="lote_sql_01",
        registros_bronze=_criar_lote_bronze_para_sql(),
        momento_processamento_utc=instante,
    )
    res_gold = job_gold.processar_camada_gold(
        resultados_silver=(res_silver,),
        momento_execucao_utc=instante,
    )

    # Injeta idioma inválido ("es-ES") que viola accepted_values: ["pt-BR"] no schema.yml
    noticia_invalida = replace(
        res_silver.noticias_silver[0],
        language_code="es-ES",
    )
    executor = ExecutorDbtAnalitico(config_sql, RAIZ_PROJETO)
    with pytest.raises(ErroContratoDbt, match="accepted_values"):
        executor.executar_pipeline_dbt_completo(
            noticias_silver=(noticia_invalida, res_silver.noticias_silver[1]),
            resultado_gold=res_gold,
        )
