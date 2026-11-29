"""Validador E2E: RSS (100 feeds) -> Bronze -> Silver -> Gold -> Trino -> OpenMetadata/Superset."""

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
from enterprise_news.armazenamento_bronze.servico_bronze import ServicoCamadaBronze
from enterprise_news.camada_sql.executor_dbt import (
    ExecutorDbtAnalitico,
    RelatorioExecucaoDbtSql,
)
from enterprise_news.gestao_configuracao.carregador_yaml import (
    carregar_configuracao_bronze_padrao,
    carregar_configuracao_governanca_padrao,
    carregar_configuracao_medallion_padrao,
    carregar_configuracao_observabilidade_padrao,
    carregar_configuracao_sql_padrao,
)
from enterprise_news.gestao_configuracao.configuracao_rss import ConfiguracaoFeedRss
from enterprise_news.governanca_catalogo.catalogo_openmetadata import (
    CatalogadorAtivosOpenMetadata,
    RelatorioCatalogoOpenMetadata,
)
from enterprise_news.governanca_catalogo.qualidade_lgpd import (
    AvaliadorGovernancaQualidadeLgpd,
    MetricasDimensoesQualidade,
    RelatorioAuditoriaLgpd,
)
from enterprise_news.ingestao_rss.transporte_http import RespostaHttpBruta
from enterprise_news.observabilidade_analytics.alertas_operacionais import (
    AlertaOperacionalDisparado,
    AvaliadorAlertasOperacionais,
    EstadoTelemetriaOperacional,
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
    RelatorioEscalaCemFeeds,
    SimuladorEscalaFeeds,
)


@final
@dataclass(frozen=True)
class RelatorioEntregaPontaAPonta:
    """Relatório final de validação E2E de todas as 8 etapas do Enterprise News Lakehouse."""

    relatorio_cem_feeds: RelatorioEscalaCemFeeds
    objetos_gravados_bronze_s3: int
    resultado_silver: ResultadoTransformacaoSilver
    resultado_gold: ResultadoTransformacaoGold
    relatorio_dbt_trino: RelatorioExecucaoDbtSql
    relatorio_openmetadata: RelatorioCatalogoOpenMetadata
    metricas_qualidade_governanca: MetricasDimensoesQualidade
    relatorio_lgpd: RelatorioAuditoriaLgpd
    relatorio_superset: RelatorioDashboardsSuperset
    alertas_avaliados: tuple[AlertaOperacionalDisparado, ...]
    aprovado_ponta_a_ponta: bool


@final
class ValidadorPontaAPonta:
    """Orquestra o teste de aceitação E2E unificando as Etapas 1 a 8."""

    def __init__(self, diretorio_raiz: Path) -> None:
        self._raiz = diretorio_raiz.resolve()

    def executar_validacao_completa(self) -> RelatorioEntregaPontaAPonta:
        """Executa o fluxo completo de 100 feeds até os 5 dashboards Superset e OpenMetadata."""
        instante_utc = datetime(2026, 11, 28, 18, 0, 0, tzinfo=UTC)

        # 1. Escala 100 feeds RSS (ingestão, retries, 304, DLQ e idempotência)
        rel_escala, registros_bronze = SimuladorEscalaFeeds.executar_simulacao_cem_feeds(
            quantidade_feeds=100
        )

        # 2. Persistência Bronze S3 e Checkpoints SQL
        cfg_bronze = carregar_configuracao_bronze_padrao(
            str(self._raiz / "config" / "camada_bronze.yaml")
        )
        cliente_s3 = ClienteObjectStorageMemoriaS3()
        checkpoints_bronze = RepositorioCheckpointsBronzeSql(":memory:")
        servico_bronze = ServicoCamadaBronze(cfg_bronze, cliente_s3, checkpoints_bronze)

        feed_amostra = ConfiguracaoFeedRss(
            identificador="g1_feed_001",
            nome="G1 Feed 001",
            url="https://g1.globo.com/rss/economia/feed_001.xml",
            habilitado=True,
            categoria="economia",
            idioma="pt-BR",
            intervalo_minutos=60,
        )
        xml_amostra = SimuladorEscalaFeeds.gerar_xml_feed_sintetico(1, "economia")
        servico_bronze.persistir_lote_bruto(
            feed=feed_amostra,
            resposta_http=RespostaHttpBruta(200, xml_amostra, {"etag": '"v1"'}),
            momento_ingestao_utc=instante_utc,
        )
        qtd_obj_bronze = len(
            cliente_s3.listar_chaves_prefixo(cfg_bronze.bucket_bronze, "bronze/")
        )

        # 3. Transformação PySpark Bronze -> Silver -> Gold (190 notícias de 95 feeds válidos)
        cfg_medallion = carregar_configuracao_medallion_padrao(
            str(self._raiz / "config" / "camadas_medallion.yaml")
        )
        job_silver = TransformadorBronzeSilver(cfg_medallion, cliente_s3)
        job_gold = TransformadorSilverGold(cfg_medallion, cliente_s3)

        res_silver = job_silver.transformar_registros_bronze(
            id_lote="lote_escala_100_feeds",
            registros_bronze=registros_bronze,
            momento_processamento_utc=instante_utc,
        )
        res_gold = job_gold.processar_camada_gold(
            resultados_silver=(res_silver,),
            momento_execucao_utc=instante_utc,
        )

        # 4. Camada SQL: dbt Core (10 modelos, 4 tipos de testes) e Trino EXPLAIN
        cfg_sql = carregar_configuracao_sql_padrao(
            str(self._raiz / "config" / "camada_sql.yaml")
        )
        executor_dbt = ExecutorDbtAnalitico(cfg_sql, self._raiz)
        rel_dbt = executor_dbt.executar_pipeline_dbt_completo(
            noticias_silver=res_silver.noticias_silver,
            resultado_gold=res_gold,
        )

        # 5. Governança: OpenMetadata (19 ativos, glossário, linhagem), qualidade e LGPD
        cfg_gov = carregar_configuracao_governanca_padrao(
            str(self._raiz / "config" / "governanca_openmetadata.yaml")
        )
        catalogador = CatalogadorAtivosOpenMetadata(cfg_gov)
        rel_om = catalogador.sincronizar_catalogo_e_linhagem(instante_utc)

        avaliador_gov = AvaliadorGovernancaQualidadeLgpd(cfg_gov)
        metricas_qual = avaliador_gov.medir_dimensoes_qualidade(
            noticias_silver=res_silver.noticias_silver,
            total_quarentena_lote=res_silver.registros_quarentenados,
        )
        rel_lgpd = avaliador_gov.auditar_conformidade_lgpd(registros_bronze)

        # 6. Apache Superset (5 Dashboards) e Alertas Operacionais
        cfg_obs = carregar_configuracao_observabilidade_padrao(
            str(self._raiz / "config" / "observabilidade_superset.yaml")
        )
        gerenciador_sup = GerenciadorDashboardsSuperset(cfg_obs)
        rel_superset = gerenciador_sup.validar_e_construir_dashboards(
            rel_dbt.resultados_consultas
        )

        avaliador_alertas = AvaliadorAlertasOperacionais(cfg_obs)
        alertas = avaliador_alertas.avaliar_todos_alertas(
            EstadoTelemetriaOperacional(
                workers_celery_ativos=4,
                mensagens_represadas_fila=0,
                feeds_com_falha_consecutiva=rel_escala.feeds_encaminhados_dlq,
                atraso_atualizacao_gold_segundos=60.0,
                taxa_aprovacao_qualidade=metricas_qual.indice_validade,
            )
        )

        aprovado = (
            rel_escala.total_feeds_elegiveis == 100
            and res_silver.registros_aceitos_silver == 190
            and len(res_gold.fact_news) == 190
            and len(rel_dbt.modelos_materializados) == 10
            and rel_om.caminho_completo_verificado
            and metricas_qual.aprovado_governanca
            and rel_lgpd.minimizacao_conformidade
            and rel_superset.todos_navegaveis
            and all(not a.disparado for a in alertas)
        )

        return RelatorioEntregaPontaAPonta(
            relatorio_cem_feeds=rel_escala,
            objetos_gravados_bronze_s3=qtd_obj_bronze,
            resultado_silver=res_silver,
            resultado_gold=res_gold,
            relatorio_dbt_trino=rel_dbt,
            relatorio_openmetadata=rel_om,
            metricas_qualidade_governanca=metricas_qual,
            relatorio_lgpd=rel_lgpd,
            relatorio_superset=rel_superset,
            alertas_avaliados=alertas,
            aprovado_ponta_a_ponta=aprovado,
        )
