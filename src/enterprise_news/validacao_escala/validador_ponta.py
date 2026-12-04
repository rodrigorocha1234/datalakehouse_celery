"""Validador ponta a ponta integrando RSS, Bronze, Silver, Gold, Trino, OpenMetadata e Superset."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import final

from enterprise_news.armazenamento_bronze.checkpoints_bronze import (
    RepositorioCheckpointsBronzeSql,
)
from enterprise_news.armazenamento_bronze.cliente_s3 import (
    ClienteObjectStorageMemoriaS3,
)
from enterprise_news.armazenamento_bronze.servico_bronze import (
    ServicoCamadaBronze,
    carregar_configuracao_bronze_padrao,
)
from enterprise_news.camada_sql.executor_dbt import (
    ExecutorDbtAnalitico,
    RelatorioExecucaoDbt,
)
from enterprise_news.gestao_configuracao.configuracao_governanca import (
    carregar_configuracao_governanca_padrao,
)
from enterprise_news.gestao_configuracao.configuracao_medallion import (
    carregar_configuracao_medallion_padrao,
)
from enterprise_news.gestao_configuracao.configuracao_observabilidade import (
    carregar_configuracao_observabilidade_padrao,
)
from enterprise_news.gestao_configuracao.configuracao_rss import ConfiguracaoFeedRss
from enterprise_news.gestao_configuracao.configuracao_sql import (
    carregar_configuracao_sql_padrao,
)
from enterprise_news.governanca_catalogo.catalogo_openmetadata import (
    CatalogadorAtivosOpenMetadata,
    RelatorioSincronizacaoCatalogo,
)
from enterprise_news.governanca_catalogo.qualidade_lgpd import (
    AvaliadorGovernancaQualidadeLgpd,
    MetricasQualidadeGovernanca,
    RelatorioConformidadeLgpd,
)
from enterprise_news.ingestao_rss.transporte_http import RespostaHttpBruta
from enterprise_news.observabilidade_analytics.alertas_operacionais import (
    AvaliadorAlertasOperacionais,
    EstadoTelemetriaOperacional,
    ResultadoAlertaOperacional,
)
from enterprise_news.observabilidade_analytics.dashboards_superset import (
    GerenciadorDashboardsSuperset,
    RelatorioDashboardsSuperset,
)
from enterprise_news.transformacao_medallion.transformador_gold import (
    ResultadoTransformacaoGold,
    TransformadorSilverGold,
)
from enterprise_news.transformacao_medallion.transformador_silver import (
    ResultadoTransformacaoSilver,
    TransformadorBronzeSilver,
)
from enterprise_news.validacao_escala.simulador_escala import (
    RelatorioSimulacaoEscala,
    SimuladorEscalaFeeds,
)


@final
@dataclass(frozen=True)
class RelatorioEntregaPontaAPonta:
    """Evidência consolidada da validação E2E de todas as camadas do Lakehouse."""

    aprovado_ponta_a_ponta: bool
    relatorio_cem_feeds: RelatorioSimulacaoEscala
    objetos_gravados_bronze_s3: int
    resultado_silver: ResultadoTransformacaoSilver
    resultado_gold: ResultadoTransformacaoGold
    relatorio_dbt_trino: RelatorioExecucaoDbt
    relatorio_openmetadata: RelatorioSincronizacaoCatalogo
    metricas_qualidade_governanca: MetricasQualidadeGovernanca
    relatorio_lgpd: RelatorioConformidadeLgpd
    relatorio_superset: RelatorioDashboardsSuperset
    alertas_avaliados: tuple[ResultadoAlertaOperacional, ...]


@final
class ValidadorPontaAPonta:
    """Executa a validação integrada das Etapas 1 a 8 em fluxo contínuo."""

    def __init__(self, diretorio_raiz: Path) -> None:
        self._diretorio_raiz = diretorio_raiz.resolve()

    def executar_validacao_completa(self) -> RelatorioEntregaPontaAPonta:
        """Executa RSS(100) → Bronze S3 → Silver → Gold → dbt/Trino → OpenMetadata → Superset."""
        instante = datetime(2026, 11, 28, 16, 0, 0, tzinfo=UTC)

        # 1. Simulação de escala com 100 feeds RSS
        rel_cem_feeds, registros_bronze = (
            SimuladorEscalaFeeds.executar_simulacao_cem_feeds(100)
        )

        # 2. Persistência de amostra na Camada Bronze S3
        config_bronze = carregar_configuracao_bronze_padrao(
            self._diretorio_raiz / "config" / "camada_bronze.yaml"
        )
        cliente_s3 = ClienteObjectStorageMemoriaS3()
        checkpoints = RepositorioCheckpointsBronzeSql(":memory:")
        servico_bronze = ServicoCamadaBronze(config_bronze, cliente_s3, checkpoints)
        feed_amostra = ConfiguracaoFeedRss(
            identificador="g1_feed_001",
            nome="G1 Amostra E2E",
            url="https://g1.globo.com/rss/simulado/g1_feed_001/",
            habilitado=True,
            categoria="Economia",
            idioma="pt-BR",
            intervalo_minutos=60,
        )
        xml_amostra = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<rss version="2.0"><channel>'
            "<title>G1 Amostra</title><link>https://g1.globo.com/</link>"
            "<description>Amostra Bronze E2E</description>"
            "<item><title>Notícia Amostra 1</title>"
            "<link>https://g1.globo.com/amostra-1.ghtml</link>"
            "<guid>amostra-1</guid><pubDate>Sat, 28 Nov 2026 15:00:00 +0000</pubDate>"
            "<description>Resumo 1</description></item>"
            "<item><title>Notícia Amostra 2</title>"
            "<link>https://g1.globo.com/amostra-2.ghtml</link>"
            "<guid>amostra-2</guid><pubDate>Sat, 28 Nov 2026 15:01:00 +0000</pubDate>"
            "<description>Resumo 2</description></item>"
            "</channel></rss>"
        )
        servico_bronze.persistir_lote_bruto(
            feed_amostra,
            RespostaHttpBruta(200, xml_amostra, {"ETag": '"e2e-v1"'}),
            instante,
        )
        objetos_bronze = len(
            cliente_s3.listar_chaves_prefixo(
                config_bronze.bucket_bronze, config_bronze.prefixo_objetos_bronze
            )
        )
        checkpoints.fechar()

        # 3. Transformação Bronze → Silver → Gold
        config_med = carregar_configuracao_medallion_padrao(
            self._diretorio_raiz / "config" / "camadas_medallion.yaml"
        )
        job_silver = TransformadorBronzeSilver(config_med, cliente_s3)
        job_gold = TransformadorSilverGold(config_med, cliente_s3)
        res_silver = job_silver.transformar_registros_bronze(
            id_lote="lote_escala_100",
            registros_bronze=registros_bronze,
            momento_processamento_utc=instante,
        )
        res_gold = job_gold.processar_camada_gold(
            resultados_silver=(res_silver,),
            momento_execucao_utc=instante,
        )

        # 4. Camada SQL: dbt Core + 5 consultas + EXPLAIN
        config_sql = carregar_configuracao_sql_padrao(
            self._diretorio_raiz / "config" / "camada_sql.yaml"
        )
        executor_dbt = ExecutorDbtAnalitico(config_sql, self._diretorio_raiz)
        rel_dbt = executor_dbt.executar_pipeline_dbt_completo(
            noticias_silver=res_silver.noticias_silver,
            resultado_gold=res_gold,
        )

        # 5. Governança OpenMetadata, 4 dimensões de qualidade e LGPD
        config_gov = carregar_configuracao_governanca_padrao(
            self._diretorio_raiz / "config" / "governanca_openmetadata.yaml"
        )
        catalogador = CatalogadorAtivosOpenMetadata(config_gov)
        rel_om = catalogador.sincronizar_catalogo_e_linhagem(instante)

        avaliador_gov = AvaliadorGovernancaQualidadeLgpd(config_gov)
        metricas_gov = avaliador_gov.medir_dimensoes_qualidade(
            noticias_silver=res_silver.noticias_silver,
            total_quarentena_lote=res_silver.registros_quarentenados,
        )
        rel_lgpd = avaliador_gov.auditar_conformidade_lgpd(registros_bronze)

        # 6. Superset (5 dashboards) e Alertas Operacionais
        config_obs = carregar_configuracao_observabilidade_padrao(
            self._diretorio_raiz / "config" / "observabilidade_superset.yaml"
        )
        gerenciador_superset = GerenciadorDashboardsSuperset(config_obs)
        rel_superset = gerenciador_superset.validar_e_construir_dashboards(
            rel_dbt.resultados_consultas
        )

        avaliador_alertas = AvaliadorAlertasOperacionais(config_obs)
        alertas = avaliador_alertas.avaliar_todos_alertas(
            EstadoTelemetriaOperacional(
                workers_celery_ativos=4,
                mensagens_represadas_fila=0,
                feeds_com_falha_consecutiva=rel_cem_feeds.feeds_encaminhados_dlq,
                atraso_atualizacao_gold_segundos=metricas_gov.atraso_medio_frescor_segundos,
                taxa_aprovacao_qualidade=metricas_gov.indice_validade,
            )
        )

        aprovado = (
            rel_om.caminho_completo_verificado
            and metricas_gov.aprovado_governanca
            and rel_lgpd.minimizacao_conformidade
            and rel_superset.todos_navegaveis
            and all(not alerta.disparado for alerta in alertas)
        )

        return RelatorioEntregaPontaAPonta(
            aprovado_ponta_a_ponta=aprovado,
            relatorio_cem_feeds=rel_cem_feeds,
            objetos_gravados_bronze_s3=objetos_bronze,
            resultado_silver=res_silver,
            resultado_gold=res_gold,
            relatorio_dbt_trino=rel_dbt,
            relatorio_openmetadata=rel_om,
            metricas_qualidade_governanca=metricas_gov,
            relatorio_lgpd=rel_lgpd,
            relatorio_superset=rel_superset,
            alertas_avaliados=alertas,
        )
