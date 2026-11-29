"""Motor de avaliação dos 5 alertas operacionais obrigatórios do Lakehouse."""

from dataclasses import dataclass
from enum import StrEnum
from typing import final

from enterprise_news.gestao_configuracao.configuracao_observabilidade import (
    ConfiguracaoObservabilidade,
)


class SeveridadeAlerta(StrEnum):
    """Níveis de severidade para alertas operacionais."""

    CRITICO = "CRITICO"
    ALTO = "ALTO"
    AVISO = "AVISO"


@final
@dataclass(frozen=True)
class EstadoTelemetriaOperacional:
    """Instantâneo das métricas operacionais do cluster para avaliação de alertas."""

    workers_celery_ativos: int
    mensagens_represadas_fila: int
    feeds_com_falha_consecutiva: int
    atraso_atualizacao_gold_segundos: float
    taxa_aprovacao_qualidade: float


@final
@dataclass(frozen=True)
class AlertaOperacionalDisparado:
    """Representa um alerta operacional acionado ou avaliado."""

    codigo_alerta: str
    nome_regra: str
    severidade: SeveridadeAlerta
    disparado: bool
    valor_observado: float
    limiar_configurado: float
    mensagem_diagnostico: str


@final
class AvaliadorAlertasOperacionais:
    """Avalia as 5 condições obrigatórias de alerta do Enterprise News Lakehouse."""

    def __init__(self, configuracao_obs: ConfiguracaoObservabilidade) -> None:
        self._limiares = configuracao_obs.limiares_alerta

    def avaliar_todos_alertas(
        self,
        estado: EstadoTelemetriaOperacional,
    ) -> tuple[AlertaOperacionalDisparado, ...]:
        """Avalia os 5 alertas: workers, fila represada, feeds falhos, atraso Gold e qualidade."""
        lim = self._limiares

        alerta_workers = AlertaOperacionalDisparado(
            codigo_alerta="ENL_ALERT_01_WORKERS_INDISPONIVEIS",
            nome_regra="Workers Celery Indisponíveis",
            severidade=SeveridadeAlerta.CRITICO,
            disparado=estado.workers_celery_ativos < lim.minimo_workers_ativos,
            valor_observado=float(estado.workers_celery_ativos),
            limiar_configurado=float(lim.minimo_workers_ativos),
            mensagem_diagnostico=(
                f"Workers ativos ({estado.workers_celery_ativos}) abaixo do mínimo "
                f"({lim.minimo_workers_ativos})."
            ),
        )

        alerta_fila = AlertaOperacionalDisparado(
            codigo_alerta="ENL_ALERT_02_FILA_REPRESADA",
            nome_regra="Fila RabbitMQ enl.* Represada",
            severidade=SeveridadeAlerta.ALTO,
            disparado=estado.mensagens_represadas_fila
            > lim.maximo_mensagens_fila_represada,
            valor_observado=float(estado.mensagens_represadas_fila),
            limiar_configurado=float(lim.maximo_mensagens_fila_represada),
            mensagem_diagnostico=(
                f"Fila com {estado.mensagens_represadas_fila} mensagens represadas "
                f"(limite: {lim.maximo_mensagens_fila_represada})."
            ),
        )

        alerta_feeds = AlertaOperacionalDisparado(
            codigo_alerta="ENL_ALERT_03_FEEDS_FALHOS",
            nome_regra="Feeds RSS com Falhas Excessivas",
            severidade=SeveridadeAlerta.ALTO,
            disparado=estado.feeds_com_falha_consecutiva > lim.maximo_feeds_falhos,
            valor_observado=float(estado.feeds_com_falha_consecutiva),
            limiar_configurado=float(lim.maximo_feeds_falhos),
            mensagem_diagnostico=(
                f"Detectados {estado.feeds_com_falha_consecutiva} feeds falhos "
                f"(limite: {lim.maximo_feeds_falhos})."
            ),
        )

        alerta_gold = AlertaOperacionalDisparado(
            codigo_alerta="ENL_ALERT_04_ATRASO_GOLD",
            nome_regra="Atraso de Atualização da Camada Gold",
            severidade=SeveridadeAlerta.AVISO,
            disparado=estado.atraso_atualizacao_gold_segundos
            > lim.atraso_maximo_gold_segundos,
            valor_observado=estado.atraso_atualizacao_gold_segundos,
            limiar_configurado=lim.atraso_maximo_gold_segundos,
            mensagem_diagnostico=(
                f"Camada Gold com atraso de {estado.atraso_atualizacao_gold_segundos}s "
                f"(máximo: {lim.atraso_maximo_gold_segundos}s)."
            ),
        )

        alerta_qualidade = AlertaOperacionalDisparado(
            codigo_alerta="ENL_ALERT_05_QUALIDADE_DEGRADADA",
            nome_regra="Testes de Qualidade Degradados",
            severidade=SeveridadeAlerta.CRITICO,
            disparado=estado.taxa_aprovacao_qualidade
            < lim.taxa_minima_qualidade_alerta,
            valor_observado=estado.taxa_aprovacao_qualidade,
            limiar_configurado=lim.taxa_minima_qualidade_alerta,
            mensagem_diagnostico=(
                f"Taxa de qualidade ({estado.taxa_aprovacao_qualidade:.2%}) inferior ao "
                f"limiar ({lim.taxa_minima_qualidade_alerta:.2%})."
            ),
        )

        return (
            alerta_workers,
            alerta_fila,
            alerta_feeds,
            alerta_gold,
            alerta_qualidade,
        )

