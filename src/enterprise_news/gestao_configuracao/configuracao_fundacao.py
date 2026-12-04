"""Modelos de configuração de fundação, isolamento e volumes persistentes."""

from dataclasses import dataclass
from pathlib import Path
from typing import final

from enterprise_news.gestao_configuracao.validadores_yaml import validar_url_http
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


@final
@dataclass(frozen=True)
class ConfiguracaoVolumes:
    """Contrato de validação de volumes bind persistentes sob a raiz do projeto."""

    raiz_volumes: str
    prefixo_volumes: str
    diretorios_obrigatorios: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.raiz_volumes.strip():
            raise ErroValidacaoConfiguracao("O diretório raiz de volumes não pode ser vazio.")
        if not self.prefixo_volumes.strip():
            raise ErroValidacaoConfiguracao("O prefixo de volumes não pode ser vazio.")
        if not self.diretorios_obrigatorios:
            raise ErroValidacaoConfiguracao(
                "A lista de diretórios obrigatórios de volumes não pode ser vazia."
            )

    def validar_caminhos_raiz(self, diretorio_raiz: Path) -> tuple[Path, ...]:
        """Valida que todos os volumes ficam sob `<raiz>/volumes/enl_*`."""
        raiz_resolvida = diretorio_raiz.resolve()
        pasta_volumes = (raiz_resolvida / self.raiz_volumes).resolve()

        if not pasta_volumes.is_relative_to(raiz_resolvida):
            raise ErroValidacaoConfiguracao(
                f"Raiz de volumes '{self.raiz_volumes}' escapa da raiz do projeto."
            )

        caminhos_validados: list[Path] = []
        for caminho_bruto in self.diretorios_obrigatorios:
            caminho_candidato = Path(caminho_bruto)
            if caminho_candidato.is_absolute():
                raise ErroValidacaoConfiguracao(
                    f"Volume '{caminho_bruto}' não pode ser caminho absoluto; "
                    f"use caminho relativo sob '{self.raiz_volumes}'."
                )

            caminho_resolvido = (raiz_resolvida / caminho_candidato).resolve()
            if not caminho_resolvido.is_relative_to(pasta_volumes):
                raise ErroValidacaoConfiguracao(
                    f"Volume '{caminho_bruto}' está fora da raiz de volumes '{pasta_volumes}'."
                )
            if caminho_resolvido.parent != pasta_volumes:
                raise ErroValidacaoConfiguracao(
                    f"Volume '{caminho_bruto}' deve ser subdiretório direto de '{pasta_volumes}'."
                )
            if not caminho_resolvido.name.startswith(self.prefixo_volumes):
                raise ErroValidacaoConfiguracao(
                    f"Volume '{caminho_bruto}' deve iniciar com o prefixo '{self.prefixo_volumes}'."
                )
            caminhos_validados.append(caminho_resolvido)

        return tuple(caminhos_validados)


@final
@dataclass(frozen=True)
class ConfiguracaoArmazenamento:
    """Configuração de buckets e endpoint S3 do object storage exclusivo."""

    endpoint_interno: str
    regiao: str
    bucket_bronze: str
    bucket_silver: str
    bucket_gold: str
    bucket_quarentena: str

    def __post_init__(self) -> None:
        validar_url_http(self.endpoint_interno, "armazenamento_objetos.endpoint_interno")
        for nome_bucket in (
            self.bucket_bronze,
            self.bucket_silver,
            self.bucket_gold,
            self.bucket_quarentena,
        ):
            if not nome_bucket.startswith("enl-"):
                raise ErroValidacaoConfiguracao(
                    f"Bucket '{nome_bucket}' deve começar com o prefixo exclusivo 'enl-'."
                )


@final
@dataclass(frozen=True)
class ConfiguracaoFilas:
    """Configuração das filas exclusivas Celery no RabbitMQ."""

    fila_ingestao: str
    fila_bronze: str
    fila_silver: str
    fila_gold: str
    fila_monitoramento: str
    fila_dlq: str

    def __post_init__(self) -> None:
        for fila in (
            self.fila_ingestao,
            self.fila_bronze,
            self.fila_silver,
            self.fila_gold,
            self.fila_monitoramento,
            self.fila_dlq,
        ):
            if not fila.startswith("enl."):
                raise ErroValidacaoConfiguracao(
                    f"Fila Celery '{fila}' deve começar com o prefixo exclusivo 'enl.'."
                )


@final
@dataclass(frozen=True)
class ConfiguracaoFundacao:
    """Configuração consolidada da Etapa 1 — Inspeção e Fundação."""

    nome_projeto: str
    ambiente: str
    fuso_horario_servicos: str
    fuso_horario_analitico: str
    prefixo_filas: str
    prefixo_servicos: str
    vhost_rabbitmq: str
    rede_docker: str
    configuracao_volumes: ConfiguracaoVolumes
    armazenamento_objetos: ConfiguracaoArmazenamento
    filas_celery: ConfiguracaoFilas

    def __post_init__(self) -> None:
        if self.fuso_horario_servicos != "America/Sao_Paulo":
            raise ErroValidacaoConfiguracao(
                "O fuso horário dos serviços deve ser 'America/Sao_Paulo'."
            )
        if self.fuso_horario_analitico != "UTC":
            raise ErroValidacaoConfiguracao(
                "O fuso horário analítico deve ser obrigatoriamente 'UTC'."
            )
        if self.prefixo_filas != "enl.":
            raise ErroValidacaoConfiguracao(
                "O prefixo das filas exclusivas deve ser 'enl.'."
            )
        if self.prefixo_servicos != "enl_":
            raise ErroValidacaoConfiguracao(
                "O prefixo dos serviços exclusivos deve ser 'enl_'."
            )
