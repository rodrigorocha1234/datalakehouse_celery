"""Modelos de configuração do Apache Superset (5 dashboards), telemetria e alertas."""

from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.validadores_yaml import (
    MapaYaml,
    extrair_booleano,
    extrair_inteiro_positivo,
    extrair_texto,
    garantir_mapa,
    garantir_sequencia,
    validar_url_http,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


def _extrair_flutuante_positivo(mapa: MapaYaml, campo: str, contexto: str) -> float:
    valor = mapa.get(campo)
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or float(valor) <= 0.0:
        raise ErroValidacaoConfiguracao(
            f"Campo '{campo}' em '{contexto}' deve ser número positivo."
        )
    return float(valor)


@final
@dataclass(frozen=True)
class EspecificacaoDashboardSuperset:
    """Especificação declarativa de um dashboard executivo no Apache Superset."""

    slug: str
    titulo: str
    mart_origem: str
    metrica_principal: str
    sql_card: str


@final
@dataclass(frozen=True)
class LimiaresAlertaOperacional:
    """Limiares para disparo dos 5 alertas operacionais obrigatórios."""

    minimo_workers_ativos: int
    maximo_mensagens_fila_represada: int
    maximo_feeds_falhos: int
    atraso_maximo_gold_segundos: float
    taxa_minima_qualidade_alerta: float


@final
@dataclass(frozen=True)
class ConfiguracaoObservabilidade:
    """Configuração tipada de Superset, Prometheus/Grafana, Loki, OpenTelemetry e alertas."""

    url_base_superset: str
    uri_sqlalchemy_trino: str
    papel_leitura_segura: str
    ocultar_colunas_sensiveis: bool
    dashboards_superset: tuple[EspecificacaoDashboardSuperset, ...]
    servico_otel: str
    endpoint_loki: str
    endpoint_prometheus: str
    prefixo_metricas_prometheus: str
    limiares_alerta: LimiaresAlertaOperacional

    @classmethod
    def carregar_de_mapa(cls, raiz: MapaYaml) -> "ConfiguracaoObservabilidade":
        """Constrói e valida ConfiguracaoObservabilidade a partir do mapa YAML."""
        secao_obs = garantir_mapa(
            raiz.get("observabilidade_analytics"), "observabilidade_analytics"
        )
        secao_sup = garantir_mapa(
            secao_obs.get("superset"), "observabilidade_analytics.superset"
        )
        secao_tel = garantir_mapa(
            secao_obs.get("telemetria"), "observabilidade_analytics.telemetria"
        )
        secao_alerta = garantir_mapa(
            secao_obs.get("regras_alerta"), "observabilidade_analytics.regras_alerta"
        )

        url_sup = extrair_texto(
            secao_sup, "url_base", "observabilidade_analytics.superset"
        )
        validar_url_http(url_sup, "observabilidade_analytics.superset.url_base")

        lista_dash_bruta = garantir_sequencia(
            secao_sup.get("dashboards"),
            "observabilidade_analytics.superset.dashboards",
        )
        dashboards: list[EspecificacaoDashboardSuperset] = []
        for idx, item_d in enumerate(lista_dash_bruta):
            ctx_d = f"observabilidade_analytics.superset.dashboards[{idx}]"
            mapa_d = garantir_mapa(item_d, ctx_d)
            dashboards.append(
                EspecificacaoDashboardSuperset(
                    slug=extrair_texto(mapa_d, "slug", ctx_d),
                    titulo=extrair_texto(mapa_d, "titulo", ctx_d),
                    mart_origem=extrair_texto(mapa_d, "mart_origem", ctx_d),
                    metrica_principal=extrair_texto(mapa_d, "metrica_principal", ctx_d),
                    sql_card=extrair_texto(mapa_d, "sql_card", ctx_d),
                )
            )

        if len(dashboards) != 5:
            raise ErroValidacaoConfiguracao(
                f"O Superset deve possuir exatamente 5 dashboards; encontrados {len(dashboards)}."
            )

        limiares = LimiaresAlertaOperacional(
            minimo_workers_ativos=extrair_inteiro_positivo(
                secao_alerta,
                "minimo_workers_ativos",
                "observabilidade_analytics.regras_alerta",
            ),
            maximo_mensagens_fila_represada=extrair_inteiro_positivo(
                secao_alerta,
                "maximo_mensagens_fila_represada",
                "observabilidade_analytics.regras_alerta",
            ),
            maximo_feeds_falhos=extrair_inteiro_positivo(
                secao_alerta,
                "maximo_feeds_falhos",
                "observabilidade_analytics.regras_alerta",
            ),
            atraso_maximo_gold_segundos=_extrair_flutuante_positivo(
                secao_alerta,
                "atraso_maximo_gold_segundos",
                "observabilidade_analytics.regras_alerta",
            ),
            taxa_minima_qualidade_alerta=_extrair_flutuante_positivo(
                secao_alerta,
                "taxa_minima_qualidade_alerta",
                "observabilidade_analytics.regras_alerta",
            ),
        )

        return cls(
            url_base_superset=url_sup,
            uri_sqlalchemy_trino=extrair_texto(
                secao_sup, "uri_sqlalchemy_trino", "observabilidade_analytics.superset"
            ),
            papel_leitura_segura=extrair_texto(
                secao_sup, "papel_leitura_segura", "observabilidade_analytics.superset"
            ),
            ocultar_colunas_sensiveis=extrair_booleano(
                secao_sup,
                "ocultar_colunas_sensiveis",
                "observabilidade_analytics.superset",
            ),
            dashboards_superset=tuple(dashboards),
            servico_otel=extrair_texto(
                secao_tel, "servico_otel", "observabilidade_analytics.telemetria"
            ),
            endpoint_loki=extrair_texto(
                secao_tel, "endpoint_loki", "observabilidade_analytics.telemetria"
            ),
            endpoint_prometheus=extrair_texto(
                secao_tel,
                "endpoint_prometheus",
                "observabilidade_analytics.telemetria",
            ),
            prefixo_metricas_prometheus=extrair_texto(
                secao_tel,
                "prefixo_metricas_prometheus",
                "observabilidade_analytics.telemetria",
            ),
            limiares_alerta=limiares,
        )

