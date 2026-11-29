"""Testes automatizados da Etapa 6 — OpenMetadata, glossário, linhagem, qualidade e LGPD."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from enterprise_news.gestao_configuracao import carregar_configuracao_governanca_padrao
from enterprise_news.governanca_catalogo import (
    AvaliadorGovernancaQualidadeLgpd,
    CatalogadorAtivosOpenMetadata,
)
from enterprise_news.nucleo_dominio import ErroConformidadeLgpd, ErroQualidadeDados
from enterprise_news.transformacao_medallion import RegistroNoticiaSilver

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


def _criar_noticias_silver_governanca() -> tuple[RegistroNoticiaSilver, ...]:
    pub = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    col = datetime(2026, 11, 28, 12, 1, 0, tzinfo=UTC)
    proc = datetime(2026, 11, 28, 12, 2, 0, tzinfo=UTC)
    return (
        RegistroNoticiaSilver(
            dedup_hash="hash_gov_01",
            batch_id="lote_gov_01",
            feed_id="g1_principal",
            guid="guid_gov_01",
            title="Relatório de governança e transparência pública",
            canonical_url="https://g1.globo.com/politica/governanca.ghtml",
            summary="Resumo público sem dados pessoais sensíveis.",
            primary_category="politica",
            language_code="pt-BR",
            published_at_utc=pub,
            collected_at_utc=col,
            processed_at_utc=proc,
        ),
        RegistroNoticiaSilver(
            dedup_hash="hash_gov_02",
            batch_id="lote_gov_01",
            feed_id="g1_economia",
            guid="guid_gov_02",
            title="Indicadores econômicos do setor de tecnologia",
            canonical_url="https://g1.globo.com/economia/indicadores.ghtml",
            summary="Resumo econômico do feed RSS oficial.",
            primary_category="economia",
            language_code="pt-BR",
            published_at_utc=pub,
            collected_at_utc=col,
            processed_at_utc=proc,
        ),
    )


def test_sincronizacao_catalogo_openmetadata_glossario_e_linhagem_ponta_a_ponta() -> None:
    config = carregar_configuracao_governanca_padrao(
        str(RAIZ_PROJETO / "config" / "governanca_openmetadata.yaml")
    )
    catalogador = CatalogadorAtivosOpenMetadata(config)
    relatorio = catalogador.sincronizar_catalogo_e_linhagem(
        momento_sincronizacao_utc=datetime(2026, 11, 28, 16, 0, 0, tzinfo=UTC)
    )

    assert relatorio.nome_glossario == "GlossarioEnterpriseNews"
    assert len(relatorio.termos_publicados) == 5
    assert len(relatorio.ativos_registrados) == 19
    assert len(relatorio.arestas_linhagem) >= 18
    assert relatorio.caminho_completo_verificado is True
    assert catalogador.validar_sequencia_ativos(relatorio.ativos_registrados) is True

    # Verifica caminhos intermediários específicos da linhagem
    assert catalogador.verificar_caminho_linhagem(
        "rss.g1_feeds",
        "trino.enl_silver.noticias_limpas.silver_noticias_limpas",
    )
    assert catalogador.verificar_caminho_linhagem(
        "trino.enl_silver.noticias_limpas.silver_noticias_limpas",
        "trino.enl_gold.marts_analiticos.mart_volume_diario",
    )
    assert catalogador.verificar_caminho_linhagem(
        "trino.enl_gold.marts_analiticos.mart_qualidade_dados",
        "superset.dashboards_analiticos",
    )


def test_medicao_4_dimensoes_qualidade_e_reprovacao_quando_degradado() -> None:
    config = carregar_configuracao_governanca_padrao(
        str(RAIZ_PROJETO / "config" / "governanca_openmetadata.yaml")
    )
    avaliador = AvaliadorGovernancaQualidadeLgpd(config)
    noticias = _criar_noticias_silver_governanca()

    metricas = avaliador.medir_dimensoes_qualidade(
        noticias_silver=noticias,
        total_quarentena_lote=0,
    )
    assert metricas.indice_completude == 1.0
    assert metricas.indice_validade == 1.0
    assert metricas.indice_unicidade == 1.0
    assert metricas.atraso_medio_frescor_segundos == 60.0
    assert metricas.aprovado_governanca is True

    # Se houver quarentena excessiva (validade 28.5%), reprova
    with pytest.raises(ErroQualidadeDados, match="reprovadas pela governança"):
        avaliador.medir_dimensoes_qualidade(
            noticias_silver=noticias,
            total_quarentena_lote=5,
        )


def test_auditoria_lgpd_minimizacao_pii_e_retencao() -> None:
    config = carregar_configuracao_governanca_padrao(
        str(RAIZ_PROJETO / "config" / "governanca_openmetadata.yaml")
    )
    avaliador = AvaliadorGovernancaQualidadeLgpd(config)

    registros_conformes = [
        {
            "feed_id": "g1_principal",
            "title": "Notícia pública",
            "canonical_url": "https://g1.globo.com/noticia.ghtml",
            "dedup_hash": "abc12345",
        }
    ]
    rel_lgpd = avaliador.auditar_conformidade_lgpd(registros_conformes)
    assert rel_lgpd.minimizacao_conformidade is True
    assert rel_lgpd.violacoes_pii_detectadas == 0
    assert rel_lgpd.retencao_dias_por_camada["bronze"] == 365
    assert rel_lgpd.retencao_dias_por_camada["quarentena"] == 90

    # Registro contendo campo PII proibido ('cpf' ou 'email_pessoal') deve falhar imediatamente
    registros_com_pii = [
        {
            "feed_id": "g1_principal",
            "title": "Notícia com vazamento",
            "cpf": "000.000.000-00",
            "email_pessoal": "Fulano@exemplo.com",
        }
    ]
    with pytest.raises(ErroConformidadeLgpd, match="Violação de minimização LGPD"):
        avaliador.auditar_conformidade_lgpd(registros_com_pii)
