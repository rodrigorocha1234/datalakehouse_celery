"""Avaliador dos 5 alertas operacionais obrigatórios do Enterprise News Lakehouse."""

from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.configuracao_observabilidade import (
    ConfiguracaoObservabilidade,
)


@final
@dataclass(frozen=True)
class EstadoTelemetriaOperacional:
    """Instantâneo operacional do Lakehouse usado para avaliação de alertas."""

    workers_celery_ativos: int
    mensagens_represadas_fila: int
    feeds_com_falha_consecutiva: int
    atraso_atualizacao_gold_segundos: float
    taxa_aprovacao_qualidade: float


@final
@dataclass(frozen=True)
class ResultadoAlertaOperacional:
    """Resultado individual da avaliação de uma regra de alerta."""

    nome_alerta: str
    severidade: str
    disparado: bool
    valor_atual: float
    limiar: float
    mensagem: str


@final
class AvaliadorAlertasOperacionais:
    """Avalia os 5 alertas críticos: workers, fila, feeds, atraso Gold e qualidade."""

    def __init__(self, configuracao_observabilidade: ConfiguracaoObservabilidade) -> None:
        self._config = configuracao_observabilidade

    def avaliar_todos_alertas(
        self,
        estado: EstadoTelemetriaOperacional,
    ) -> tuple[ResultadoAlertaOperacional, ...]:
        """Avalia todas as 5 regras de alerta configuradas em YAML."""
        alerta_workers = ResultadoAlertaOperacional(
            nome_alerta="workers_indisponiveis",
            severidade="CRITICO",
            disparado=(estado.workers_celery_ativos < self._config.minimo_workers_ativos),
            valor_atual=float(estado.workers_celery_ativos),
            limiar=float(self._config.minimo_workers_ativos),
            mensagem=(
                f"Workers Celery ativos: {estado.workers_celery_ativos} "
                f"(mínimo exigido: {self._config.minimo_workers_ativos})."
            ),
        )
        alerta_fila = ResultadoAlertaOperacional(
            nome_alerta="fila_represada",
            severidade="ALTO",
            disparado=(
                estado.mensagens_represadas_fila
                > self._config.maximo_mensagens_fila_represada
            ),
            valor_atual=float(estado.mensagens_represadas_fila),
            limiar=float(self._config.maximo_mensagens_fila_represada),
            mensagem=(
                f"Mensagens represadas em fila: {estado.mensagens_represadas_fila} "
                f"(máximo: {self._config.maximo_mensagens_fila_represada})."
            ),
        )
        alerta_feeds = ResultadoAlertaOperacional(
            nome_alerta="feeds_falhos",
            severidade="ALTO",
            disparado=(
                estado.feeds_com_falha_consecutiva > self._config.maximo_feeds_falhos
            ),
            valor_atual=float(estado.feeds_com_falha_consecutiva),
            limiar=float(self._config.maximo_feeds_falhos),
            mensagem=(
                f"Feeds com falha consecutiva: {estado.feeds_com_falha_consecutiva} "
                f"(máximo: {self._config.maximo_feeds_falhos})."
            ),
        )
        alerta_gold = ResultadoAlertaOperacional(
            nome_alerta="atraso_camada_gold",
            severidade="ALTO",
            disparado=(
                estado.atraso_atualizacao_gold_segundos
                > self._config.atraso_maximo_gold_segundos
            ),
            valor_atual=estado.atraso_atualizacao_gold_segundos,
            limiar=self._config.atraso_maximo_gold_segundos,
            mensagem=(
                f"Atraso de atualização Gold: "
                f"{estado.atraso_atualizacao_gold_segundos:.1f}s "
                f"(máximo: {self._config.atraso_maximo_gold_segundos:.1f}s)."
            ),
        )
        alerta_qualidade = ResultadoAlertaOperacional(
            nome_alerta="qualidade_dados_degradada",
            severidade="CRITICO",
            disparado=(
                estado.taxa_aprovacao_qualidade
                < self._config.taxa_minima_qualidade_alerta
            ),
            valor_atual=estado.taxa_aprovacao_qualidade,
            limiar=self._config.taxa_minima_qualidade_alerta,
            mensagem=(
                f"Taxa de aprovação de qualidade: "
                f"{estado.taxa_aprovacao_qualidade:.2%} "
                f"(mínimo: {self._config.taxa_minima_qualidade_alerta:.2%})."
            ),
        )

        return (
            alerta_workers,
            alerta_fila,
            alerta_feeds,
            alerta_gold,
            alerta_qualidade,
        )
