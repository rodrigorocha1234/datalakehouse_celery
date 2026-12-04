"""Modelos e carregador de configuração do Superset, Telemetria e Alertas."""

from dataclasses import dataclass
from pathlib import Path
from typing import final

from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.validadores_yaml import (
    obter_booleano_obrigatorio,
    obter_decimal_obrigatorio,
    obter_inteiro_obrigatorio,
    obter_lista_mapas,
    obter_mapa_obrigatorio,
    obter_texto_obrigatorio,
    validar_url_http,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


@final
@dataclass(frozen=True)
class DefinicaoDashboardSuperset:
    """Definição declarativa de um dashboard Apache Superset conectado a um Data Mart."""

    slug: str
    titulo: str
    mart_origem: str
    metrica_principal: str
    sql_card: str


@final
@dataclass(frozen=True)
class ConfiguracaoObservabilidade:
    """Configuração validada de Superset, Prometheus/Loki/OTel e regras de alerta."""

    url_base_superset: str
    uri_sqlalchemy_trino: str
    papel_leitura_segura: str
    ocultar_colunas_sensiveis: bool
    dashboards: tuple[DefinicaoDashboardSuperset, ...]
    servico_otel: str
    endpoint_loki: str
    endpoint_prometheus: str
    prefixo_metricas_prometheus: str
    minimo_workers_ativos: int
    maximo_mensagens_fila_represada: int
    maximo_feeds_falhos: int
    atraso_maximo_gold_segundos: float
    taxa_minima_qualidade_alerta: float

    def __post_init__(self) -> None:
        validar_url_http(
            self.url_base_superset, "observabilidade_analytics.superset.url_base"
        )
        validar_url_http(
            self.endpoint_loki, "observabilidade_analytics.telemetria.endpoint_loki"
        )
        validar_url_http(
            self.endpoint_prometheus,
            "observabilidade_analytics.telemetria.endpoint_prometheus",
        )
        if len(self.dashboards) < 5:
            raise ErroValidacaoConfiguracao(
                "São obrigatórios ao menos 5 dashboards configurados no Superset."
            )
        if not (0.0 <= self.taxa_minima_qualidade_alerta <= 1.0):
            raise ErroValidacaoConfiguracao(
                "taxa_minima_qualidade_alerta deve estar entre 0.0 e 1.0."
            )


def carregar_configuracao_observabilidade_padrao(
    caminho_arquivo: str | Path,
) -> ConfiguracaoObservabilidade:
    """Carrega e valida `config/observabilidade_superset.yaml`."""
    raiz = CarregadorConfiguracao.carregar_mapa_yaml(Path(caminho_arquivo))
    obs = obter_mapa_obrigatorio(raiz, "observabilidade_analytics", "raiz")
    sup = obter_mapa_obrigatorio(obs, "superset", "observabilidade_analytics")
    tel = obter_mapa_obrigatorio(obs, "telemetria", "observabilidade_analytics")
    alertas = obter_mapa_obrigatorio(obs, "regras_alerta", "observabilidade_analytics")

    dashboards_brutos = obter_lista_mapas(sup, "dashboards", "superset")
    dashboards = tuple(
        DefinicaoDashboardSuperset(
            slug=obter_texto_obrigatorio(d, "slug", "superset.dashboards"),
            titulo=obter_texto_obrigatorio(d, "titulo", "superset.dashboards"),
            mart_origem=obter_texto_obrigatorio(
                d, "mart_origem", "superset.dashboards"
            ),
            metrica_principal=obter_texto_obrigatorio(
                d, "metrica_principal", "superset.dashboards"
            ),
            sql_card=obter_texto_obrigatorio(d, "sql_card", "superset.dashboards"),
        )
        for d in dashboards_brutos
    )

    return ConfiguracaoObservabilidade(
        url_base_superset=obter_texto_obrigatorio(sup, "url_base", "superset"),
        uri_sqlalchemy_trino=obter_texto_obrigatorio(
            sup, "uri_sqlalchemy_trino", "superset"
        ),
        papel_leitura_segura=obter_texto_obrigatorio(
            sup, "papel_leitura_segura", "superset"
        ),
        ocultar_colunas_sensiveis=obter_booleano_obrigatorio(
            sup, "ocultar_colunas_sensiveis", "superset"
        ),
        dashboards=dashboards,
        servico_otel=obter_texto_obrigatorio(tel, "servico_otel", "telemetria"),
        endpoint_loki=obter_texto_obrigatorio(tel, "endpoint_loki", "telemetria"),
        endpoint_prometheus=obter_texto_obrigatorio(
            tel, "endpoint_prometheus", "telemetria"
        ),
        prefixo_metricas_prometheus=obter_texto_obrigatorio(
            tel, "prefixo_metricas_prometheus", "telemetria"
        ),
        minimo_workers_ativos=obter_inteiro_obrigatorio(
            alertas, "minimo_workers_ativos", "regras_alerta"
        ),
        maximo_mensagens_fila_represada=obter_inteiro_obrigatorio(
            alertas, "maximo_mensagens_fila_represada", "regras_alerta"
        ),
        maximo_feeds_falhos=obter_inteiro_obrigatorio(
            alertas, "maximo_feeds_falhos", "regras_alerta"
        ),
        atraso_maximo_gold_segundos=obter_decimal_obrigatorio(
            alertas, "atraso_maximo_gold_segundos", "regras_alerta"
        ),
        taxa_minima_qualidade_alerta=obter_decimal_obrigatorio(
            alertas, "taxa_minima_qualidade_alerta", "regras_alerta"
        ),
    )
