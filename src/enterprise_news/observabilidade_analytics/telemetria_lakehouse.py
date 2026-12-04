"""Coletor de telemetria Prometheus, logs estruturados Loki e spans OpenTelemetry."""

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, final

from enterprise_news.gestao_configuracao.configuracao_observabilidade import (
    ConfiguracaoObservabilidade,
)
from enterprise_news.persistencia_operacional.modelos_operacionais import obter_utc_agora

CHAVES_SENSIVEIS_LOG: Final[frozenset[str]] = frozenset(
    {
        "password",
        "senha",
        "secret",
        "token",
        "api_key",
        "authorization",
        "cpf",
        "rg",
        "email_pessoal",
    }
)


@final
@dataclass(frozen=True)
class EntradaLogLoki:
    """Registro de log estruturado em JSON sanitizado para envio ao Grafana Loki."""

    nivel: str
    mensagem: str
    camada: str
    componente: str
    linha_json: str
    instante_utc: datetime


@final
@dataclass(frozen=True)
class SpanOpenTelemetry:
    """Span distribuído no padrão OpenTelemetry para rastreamento de pipelines."""

    trace_id: str
    span_id: str
    servico: str
    nome_operacao: str
    camada_medallion: str
    duracao_ms: float
    atributos: Mapping[str, str]
    iniciado_em_utc: datetime
    finalizado_em_utc: datetime


@final
class ColetorTelemetriaLakehouse:
    """Centraliza métricas Prometheus, logs JSON sanitizados (Loki) e spans OTel."""

    def __init__(self, configuracao_observabilidade: ConfiguracaoObservabilidade) -> None:
        self._config = configuracao_observabilidade
        self._contadores: dict[str, float] = {}
        self._gauges: dict[str, float] = {}
        self._logs_loki: list[EntradaLogLoki] = []
        self._spans_otel: list[SpanOpenTelemetry] = []

    @property
    def logs_loki(self) -> tuple[EntradaLogLoki, ...]:
        """Logs estruturados registrados na sessão."""
        return tuple(self._logs_loki)

    @property
    def spans_otel(self) -> tuple[SpanOpenTelemetry, ...]:
        """Spans OpenTelemetry registrados na sessão."""
        return tuple(self._spans_otel)

    def incrementar_contador(self, nome: str, valor: float = 1.0) -> None:
        """Incrementa um contador Prometheus com o prefixo exclusivo do projeto."""
        chave = self._normalizar_nome_metrica(nome)
        self._contadores[chave] = self._contadores.get(chave, 0.0) + float(valor)

    def definir_gauge(self, nome: str, valor: float) -> None:
        """Define o valor atual de um gauge Prometheus com o prefixo exclusivo."""
        chave = self._normalizar_nome_metrica(nome)
        self._gauges[chave] = float(valor)

    def exportar_formato_prometheus(self) -> str:
        """Renderiza contadores e gauges em formato texto de exposição Prometheus."""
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
        *,
        nivel: str,
        mensagem: str,
        camada: str,
        componente: str,
        campos_extras: Mapping[str, object] | None = None,
        instante_utc: datetime | None = None,
    ) -> EntradaLogLoki:
        """Registra log estruturado JSON removendo qualquer campo sensível/segredo."""
        instante = self._normalizar_utc(instante_utc)
        carga: dict[str, str] = {
            "timestamp_utc": instante.isoformat(),
            "service": self._config.servico_otel,
            "level": nivel.upper(),
            "layer": camada,
            "component": componente,
            "message": mensagem,
        }
        if campos_extras is not None:
            for chave, valor in campos_extras.items():
                chave_norm = str(chave).strip()
                if chave_norm.lower() in CHAVES_SENSIVEIS_LOG:
                    continue
                carga[chave_norm] = str(valor)

        linha_json = json.dumps(carga, ensure_ascii=False, sort_keys=True)
        entrada = EntradaLogLoki(
            nivel=nivel.upper(),
            mensagem=mensagem,
            camada=camada,
            componente=componente,
            linha_json=linha_json,
            instante_utc=instante,
        )
        self._logs_loki.append(entrada)
        return entrada

    def registrar_span_otel(
        self,
        *,
        nome_operacao: str,
        camada_medallion: str,
        iniciado_em_utc: datetime,
        finalizado_em_utc: datetime,
        atributos: Mapping[str, object] | None = None,
    ) -> SpanOpenTelemetry:
        """Registra um span OpenTelemetry com trace_id de 32 hex chars e duração em ms."""
        ini = self._normalizar_utc(iniciado_em_utc)
        fim = self._normalizar_utc(finalizado_em_utc)
        duracao_ms = max(0.0, round((fim - ini).total_seconds() * 1000.0, 2))
        atributos_limpos: dict[str, str] = {}
        if atributos is not None:
            for chave, valor in atributos.items():
                if str(chave).strip().lower() in CHAVES_SENSIVEIS_LOG:
                    continue
                atributos_limpos[str(chave)] = str(valor)

        span = SpanOpenTelemetry(
            trace_id=uuid.uuid4().hex,
            span_id=uuid.uuid4().hex[:16],
            servico=self._config.servico_otel,
            nome_operacao=nome_operacao,
            camada_medallion=camada_medallion,
            duracao_ms=duracao_ms,
            atributos=atributos_limpos,
            iniciado_em_utc=ini,
            finalizado_em_utc=fim,
        )
        self._spans_otel.append(span)
        return span

    def _normalizar_nome_metrica(self, nome: str) -> str:
        prefixo = self._config.prefixo_metricas_prometheus.rstrip("_")
        if nome.startswith(f"{prefixo}_"):
            return nome
        return f"{prefixo}_{nome}"

    @staticmethod
    def _normalizar_utc(momento: datetime | None) -> datetime:
        if momento is None:
            return obter_utc_agora()
        if momento.tzinfo is None:
            return momento.replace(tzinfo=UTC)
        return momento.astimezone(UTC)
