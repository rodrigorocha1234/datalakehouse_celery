"""Testes automatizados da Etapa 7 — Superset (5 Dashboards), Telemetria e Alertas."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from enterprise_news.armazenamento_bronze import ClienteObjectStorageMemoriaS3
from enterprise_news.camada_sql import ExecutorDbtAnalitico
from enterprise_news.gestao_configuracao import (
    carregar_configuracao_medallion_padrao,
    carregar_configuracao_observabilidade_padrao,
    carregar_configuracao_sql_padrao,
)
from enterprise_news.nucleo_dominio import ErroDashboardSuperset
from enterprise_news.observabilidade_analytics import (
    AvaliadorAlertasOperacionais,
    ColetorTelemetriaLakehouse,
    EstadoTelemetriaOperacional,
    GerenciadorDashboardsSuperset,
)
from enterprise_news.transformacao_medallion import (
    TransformadorBronzeSilver,
    TransformadorSilverGold,
)

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


def _executar_consultas_marts_para_superset() -> dict[str, tuple[dict[str, object], ...]]:
    config_med = carregar_configuracao_medallion_padrao(
        str(RAIZ_PROJETO / "config" / "camadas_medallion.yaml")
    )
    config_sql = carregar_configuracao_sql_padrao(
        str(RAIZ_PROJETO / "config" / "camada_sql.yaml")
    )
    cliente_s3 = ClienteObjectStorageMemoriaS3()
    job_s = TransformadorBronzeSilver(config_med, cliente_s3)
    job_g = TransformadorSilverGold(config_med, cliente_s3)

    lote = [
        {
            "batch_id": "lote_sup_01",
            "feed_id": "g1_principal",
            "guid": "guid_sup_1",
            "title": "Dashboard executivo de notícias do Lakehouse",
            "link": "https://g1.globo.com/noticia-superset.ghtml",
            "summary": "Resumo analítico.",
            "categories": ["Notícias"],
            "published_at_utc": "2026-11-28T10:00:00+00:00",
            "collected_at_utc": "2026-11-28T10:01:00+00:00",
            "dedup_hash": "hash_sup_01",
        }
    ]
    inst = datetime(2026, 11, 28, 11, 0, 0, tzinfo=UTC)
    res_s = job_s.transformar_registros_bronze("lote_sup_01", lote, inst)
    res_g = job_g.processar_camada_gold((res_s,), inst)

    exec_dbt = ExecutorDbtAnalitico(config_sql, RAIZ_PROJETO)
    rel_dbt = exec_dbt.executar_pipeline_dbt_completo(res_s.noticias_silver, res_g)
    return {
        k: tuple(dict(linha) for linha in v)
        for k, v in rel_dbt.resultados_consultas.items()
    }


def test_validacao_5_dashboards_superset_conectados_ao_trino_sem_dados_sensiveis() -> None:
    config_obs = carregar_configuracao_observabilidade_padrao(
        str(RAIZ_PROJETO / "config" / "observabilidade_superset.yaml")
    )
    gerenciador = GerenciadorDashboardsSuperset(config_obs)
    resultados_marts = _executar_consultas_marts_para_superset()

    relatorio = gerenciador.validar_e_construir_dashboards(resultados_marts)
    assert relatorio.todos_navegaveis is True
    assert len(relatorio.cards_validados) == 5

    titulos = {c.titulo_dashboard for c in relatorio.cards_validados}
    assert titulos == {
        "News Overview",
        "RSS Monitoring",
        "Data Quality",
        "Lakehouse Operations",
        "News Analytics",
    }

    # Testa bloqueio de vazamento caso coluna sensível apareça no resultado
    resultados_contaminados = dict(resultados_marts)
    resultados_contaminados["volume_diario"] = (
        {
            "date_key": 20261128,
            "total_news": 1,
            "cpf": "123.456.789-00",
        },
    )
    with pytest.raises(ErroDashboardSuperset, match="colunas sensíveis"):
        gerenciador.validar_e_construir_dashboards(resultados_contaminados)


def test_telemetria_prometheus_loki_e_spans_opentelemetry() -> None:
    config_obs = carregar_configuracao_observabilidade_padrao(
        str(RAIZ_PROJETO / "config" / "observabilidade_superset.yaml")
    )
    coletor = ColetorTelemetriaLakehouse(config_obs)

    coletor.incrementar_contador("rss_itens_coletados_total", 42.0)
    coletor.definir_gauge("workers_ativos", 4.0)
    texto_prom = coletor.exportar_formato_prometheus()
    assert "enl_lakehouse_rss_itens_coletados_total 42.0" in texto_prom
    assert "enl_lakehouse_workers_ativos 4.0" in texto_prom

    ini = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    fim = datetime(2026, 11, 28, 12, 0, 2, tzinfo=UTC)
    log = coletor.registrar_log_loki(
        nivel="INFO",
        mensagem="Lote processado com sucesso",
        camada="silver",
        componente="transformador_silver",
        campos_extras={"batch_id": "lote_01", "password": "nao_deve_ser_logado"},
        instante_utc=fim,
    )
    assert "nao_deve_ser_logado" not in log.linha_json
    assert '"batch_id": "lote_01"' in log.linha_json

    span = coletor.registrar_span_otel(
        nome_operacao="transformar_bronze_para_silver",
        camada_medallion="silver",
        iniciado_em_utc=ini,
        finalizado_em_utc=fim,
        atributos={"batch_id": "lote_01"},
    )
    assert span.duracao_ms == 2000.0
    assert len(span.trace_id) == 32
    assert len(coletor.logs_loki) == 1
    assert len(coletor.spans_otel) == 1


def test_avaliacao_5_alertas_operacionais_saudavel_e_degradado() -> None:
    config_obs = carregar_configuracao_observabilidade_padrao(
        str(RAIZ_PROJETO / "config" / "observabilidade_superset.yaml")
    )
    avaliador = AvaliadorAlertasOperacionais(config_obs)

    # 1. Estado 100% saudável -> nenhum alerta disparado
    estado_saudavel = EstadoTelemetriaOperacional(
        workers_celery_ativos=4,
        mensagens_represadas_fila=12,
        feeds_com_falha_consecutiva=0,
        atraso_atualizacao_gold_segundos=120.0,
        taxa_aprovacao_qualidade=0.98,
    )
    alertas_ok = avaliador.avaliar_todos_alertas(estado_saudavel)
    assert len(alertas_ok) == 5
    assert all(not a.disparado for a in alertas_ok)

    # 2. Estado totalmente degradado -> todos os 5 alertas disparados
    estado_critico = EstadoTelemetriaOperacional(
        workers_celery_ativos=0,
        mensagens_represadas_fila=1200,
        feeds_com_falha_consecutiva=8,
        atraso_atualizacao_gold_segundos=9500.0,
        taxa_aprovacao_qualidade=0.65,
    )
    alertas_disparados = avaliador.avaliar_todos_alertas(estado_critico)
    assert len(alertas_disparados) == 5
    assert all(a.disparado for a in alertas_disparados)
