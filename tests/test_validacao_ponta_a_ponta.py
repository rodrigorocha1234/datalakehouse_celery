"""Testes automatizados da Etapa 8 — Escala 100 feeds RSS e validação E2E completa."""

from pathlib import Path

from enterprise_news.validacao_escala import (
    SimuladorEscalaFeeds,
    ValidadorPontaAPonta,
)

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


def test_simulacao_escala_100_feeds_isolamento_retries_304_dlq_e_idempotencia() -> None:
    relatorio, registros_bronze = SimuladorEscalaFeeds.executar_simulacao_cem_feeds(100)

    assert relatorio.total_feeds_configurados == 100
    assert relatorio.total_feeds_elegiveis == 100
    assert relatorio.feeds_sucesso_200 == 95  # 90 diretos + 5 recuperados após retry
    assert relatorio.feeds_recuperados_apos_retry == 5
    assert relatorio.feeds_nao_modificados_304 == 3
    assert relatorio.feeds_encaminhados_dlq == 2
    assert relatorio.total_noticias_unicas_inseridas == 190
    assert relatorio.total_duplicadas_idempotencia == 2
    assert relatorio.throughput_feeds_por_segundo > 10.0
    assert len(registros_bronze) == 190


def test_validacao_ponta_a_ponta_rss_bronze_silver_gold_trino_openmetadata_superset() -> None:
    validador = ValidadorPontaAPonta(RAIZ_PROJETO)
    entrega = validador.executar_validacao_completa()

    assert entrega.aprovado_ponta_a_ponta is True
    assert entrega.relatorio_cem_feeds.total_feeds_elegiveis == 100
    assert entrega.objetos_gravados_bronze_s3 == 3  # 1 payload + 2 itens da amostra Bronze S3
    assert entrega.resultado_silver.registros_aceitos_silver == 190
    assert len(entrega.resultado_gold.fact_news) == 190
    assert len(entrega.resultado_gold.dim_source) == 95
    assert len(entrega.resultado_gold.dim_category) == 5
    assert len(entrega.relatorio_dbt_trino.modelos_materializados) == 10
    assert len(entrega.relatorio_dbt_trino.planos_explain) == 5
    assert entrega.relatorio_openmetadata.caminho_completo_verificado is True
    assert entrega.metricas_qualidade_governanca.aprovado_governanca is True
    assert entrega.relatorio_lgpd.minimizacao_conformidade is True
    assert entrega.relatorio_superset.todos_navegaveis is True
    assert len(entrega.relatorio_superset.cards_validados) == 5
    assert all(not a.disparado for a in entrega.alertas_avaliados)

