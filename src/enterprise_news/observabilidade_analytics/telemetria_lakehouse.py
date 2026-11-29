"""Instrumentação Prometheus, logs estruturados Loki e spans OpenTelemetry do Lakehouse."""

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import final

from enterprise_news.gestao_configuracao.configuracao_observabilidade import (
    ConfiguracaoObservabilidade,
)


@final
@dataclass(frozen=True)
class SpanOpenTelemetry:
    """Span distribuído compatível com o modelo OpenTelemetry para rastreamento de etapas."""

    trace_id: str
    span_id: str
    servico: str
    nome_operacao: str
    camada_medallion: str
    iniciado_em_utc: datetime
    finalizado_em_utc: datetime
    duracao_ms: float
    atributos: Mapping[str, str]
    status_ok: bool


@final
@dataclass(frozen=True)
class EntradaLogLoki:
    """Entrada de log estruturado em JSON pronta para envio ao Loki."""

    timestamp_ns: str
    nivel: str
    mensagem: str
    rotulos_loki: Mapping[str, str]
    linha_json: str


@final
class ColetorTelemetriaLakehouse:
    """Gerencia contadores/gauges Prometheus, logs estruturados Loki e spans OpenTelemetry."""

    def __init__(self, configuracao_obs: ConfiguracaoObservabilidade) -> None:
        self._config = configuracao_obs
        self._contadores: dict[str, float] = {}
        self._gauges: dict[str, float] = {}
        self._logs_loki: list[EntradaLogLoki] = []
        self._spans_otel: list[SpanOpenTelemetry] = []

    @property
    def logs_loki(self) -> tuple[EntradaLogLoki, ...]:
        return tuple(self._logs_loki)

    @property
    def spans_otel(self) -> tuple[SpanOpenTelemetry, ...]:
        return tuple(self._spans_otel)

    def incrementar_contador(self, nome_metrica: str, valor: float = 1.0) -> None:
        """Incrementa um contador Prometheus com o prefixo configurado."""
        chave = f"{self._config.prefixo_metricas_prometheus}_{nome_metrica}"
        self._contadores[chave] = self._contadores.get(chave, 0.0) + valor

    def definir_gauge(self, nome_metrica: str, valor: float) -> None:
        """Define o valor atual de um gauge Prometheus com o prefixo configurado."""
        chave = f"{self._config.prefixo_metricas_prometheus}_{nome_metrica}"
        self._gauges[chave] = valor

    def exportar_formato_prometheus(self) -> str:
        """Exporta contadores e gauges no formato textual oficial do Prometheus."""
        linhas: list[str] = []
        for chave, valor in sorted(self._contadores.items()):
            linhas.append(f"# TYPE {chave} counter")
            linhas.append(f"{chave} {valor}")
        for chave, valor in sorted(self._gauges.items()):
            linhas.append(f"# TYPE {chave} gauge")
            linhas.append(f"{chave} {valor}")
        return "\n".join(linhas) + ("\n" if linhas else "")

    def registrar_log_loki(
        self,
        nivel: str,
        mensagem: str,
        camada: str,
        componente: str,
        campos_extras: Mapping[str, str] | None = None,
        instante_utc: datetime | None = None,
    ) -> EntradaLogLoki:
        """Registra um evento de log estruturado com rótulos indexáveis pelo Grafana Loki."""
        agora = (
            instante_utc.astimezone(UTC)
            if instante_utc is not None
            else datetime.now(tz=UTC)
        )
        ts_ns = str(int(agora.timestamp() * 1_000_000_000))
        rotulos = {
            "service": self._config.servico_otel,
            "layer": camada,
            "component": componente,
            "level": nivel.upper(),
        }
        corpo: dict[str, object] = {
            "timestamp_utc": agora.isoformat(),
            "level": nivel.upper(),
            "message": mensagem,
            "layer": camada,
            "component": componente,
        }
        if campos_extras:
            for k, v in campos_extras.items():
                if k.lower() not in ("password", "secret", "token"):
                    corpo[k] = v

        entrada = EntradaLogLoki(
            timestamp_ns=ts_ns,
            nivel=nivel.upper(),
            mensagem=mensagem,
            rotulos_loki=rotulos,
            linha_json=json.dumps(corpo, ensure_ascii=False, sort_keys=True),
        )
        self._logs_loki.append(entrada)
        return entrada

    def registrar_span_otel(
        self,
        nome_operacao: str,
        camada_medallion: str,
        iniciado_em_utc: datetime,
        finalizado_em_utc: datetime,
        atributos: Mapping[str, str] | None = None,
        status_ok: bool = True,
    ) -> SpanOpenTelemetry:
        """Cria e armazena um span OpenTelemetry com trace_id e span_id hexadecimais."""
        ini = iniciado_em_utc.astimezone(UTC)
        fim = finalizado_em_utc.astimezone(UTC)
        duracao_ms = round(max(0.0, (fim - ini).total_seconds() * 1000.0), 3)

        span = SpanOpenTelemetry(
            trace_id=uuid.uuid4().hex,
            span_id=uuid.uuid4().hex[:16],
            servico=self._config.servico_otel,
            nome_operacao=nome_operacao,
            camada_medallion=camada_medallion,
            iniciado_em_utc=ini,
            finalizado_em_utc=fim,
            duracao_ms=duracao_ms,
            atributos=dict(atributos) if atributos is not None else {},
            status_ok=status_ok,
        )
        self._spans_otel.append(span)
        return span
