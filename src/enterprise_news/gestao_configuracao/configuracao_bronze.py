"""Modelos de configuração da Camada Bronze, S3, retenção e resiliência."""

from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.validadores_yaml import validar_url_http
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


@final
@dataclass(frozen=True)
class PoliticaRetencaoBronze:
    """Política de retenção e imutabilidade da Camada Bronze."""

    dias_retencao_payload_bruto: int
    dias_retencao_quarentena: int
    dias_retencao_checkpoints_sql: int
    politica_imutabilidade: str

    def __post_init__(self) -> None:
        if self.dias_retencao_payload_bruto <= 0:
            raise ErroValidacaoConfiguracao(
                "dias_retencao_payload_bruto deve ser maior que zero."
            )
        if self.dias_retencao_quarentena <= 0:
            raise ErroValidacaoConfiguracao(
                "dias_retencao_quarentena deve ser maior que zero."
            )
        if self.dias_retencao_checkpoints_sql <= 0:
            raise ErroValidacaoConfiguracao(
                "dias_retencao_checkpoints_sql deve ser maior que zero."
            )
        if not self.politica_imutabilidade.strip():
            raise ErroValidacaoConfiguracao(
                "politica_imutabilidade não pode ser vazia."
            )


@final
@dataclass(frozen=True)
class ConfiguracaoBronze:
    """Configuração completa da Camada Bronze carregada de `config/camada_bronze.yaml`."""

    endpoint_url: str
    regiao: str
    bucket_bronze: str
    bucket_quarentena: str
    prefixo_objetos_bronze: str
    prefixo_objetos_quarentena: str
    forcar_path_style: bool
    politica_retencao: PoliticaRetencaoBronze
    permitir_replay_lote_parcial: bool
    quarentenar_payload_invalido: bool
    validar_checksum_sha256: bool

    def __post_init__(self) -> None:
        validar_url_http(self.endpoint_url, "bronze.armazenamento_s3.endpoint_url")
        if not self.bucket_bronze.startswith("enl-"):
            raise ErroValidacaoConfiguracao(
                f"Bucket Bronze '{self.bucket_bronze}' deve começar com 'enl-'."
            )
        if not self.bucket_quarentena.startswith("enl-"):
            raise ErroValidacaoConfiguracao(
                f"Bucket Quarentena '{self.bucket_quarentena}' deve começar com 'enl-'."
            )
        if not self.prefixo_objetos_bronze.strip():
            raise ErroValidacaoConfiguracao(
                "prefixo_objetos_bronze não pode ser vazio."
            )
        if not self.prefixo_objetos_quarentena.strip():
            raise ErroValidacaoConfiguracao(
                "prefixo_objetos_quarentena não pode ser vazio."
            )
