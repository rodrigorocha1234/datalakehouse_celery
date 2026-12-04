"""Modelos de configuração para ingestão de feeds RSS do G1."""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import final

from enterprise_news.gestao_configuracao.validadores_yaml import validar_url_https
from enterprise_news.nucleo_dominio.excecoes_dominio import ErroValidacaoConfiguracao


@final
@dataclass(frozen=True)
class ConfiguracaoFeedRss:
    """Configuração validada de um feed RSS individual."""

    identificador: str
    nome: str
    url: str
    habilitado: bool
    categoria: str
    idioma: str
    intervalo_minutos: int

    def __post_init__(self) -> None:
        if not self.identificador.strip():
            raise ErroValidacaoConfiguracao("O identificador do feed RSS não pode ser vazio.")
        if not self.nome.strip():
            raise ErroValidacaoConfiguracao(
                f"O nome do feed '{self.identificador}' não pode ser vazio."
            )
        validar_url_https(self.url, f"rss.feeds[{self.identificador}].url")
        if self.intervalo_minutos <= 0:
            raise ErroValidacaoConfiguracao(
                f"O intervalo do feed '{self.identificador}' deve ser positivo; "
                f"recebido: {self.intervalo_minutos}."
            )


@final
@dataclass(frozen=True)
class ConfiguracaoRss:
    """Configuração global e lista de feeds RSS do G1."""

    fonte: str
    habilitado: bool
    intervalo_padrao_minutos: int
    tempo_limite_segundos: int
    maximo_tentativas: int
    recuo_tentativa_segundos: int
    fila_celery: str
    feeds: tuple[ConfiguracaoFeedRss, ...]
    recuo_maximo_segundos: int = 300
    jitter_tentativa: bool = True
    limite_requisicoes_por_minuto: int = 30
    capacidade_maxima_feeds: int = 100
    agente_usuario: str = "EnterpriseNewsLakehouse/0.1 (+https://g1.globo.com)"
    fila_dlq: str = "enl.ops.dlq"
    exchange_dlx: str = "enl.dlx"
    ttl_bloqueio_segundos: int = 300

    def __post_init__(self) -> None:
        if not self.fonte.strip():
            raise ErroValidacaoConfiguracao("O campo 'rss.source' não pode ser vazio.")
        if self.intervalo_padrao_minutos <= 0:
            raise ErroValidacaoConfiguracao(
                "O intervalo padrão de RSS deve ser maior que zero."
            )
        if self.tempo_limite_segundos <= 0:
            raise ErroValidacaoConfiguracao(
                "O tempo limite de requisição RSS deve ser maior que zero."
            )
        if self.maximo_tentativas < 0:
            raise ErroValidacaoConfiguracao(
                "O máximo de tentativas RSS não pode ser negativo."
            )
        if self.recuo_tentativa_segundos < 0:
            raise ErroValidacaoConfiguracao(
                "O tempo de recuo de tentativa RSS não pode ser negativo."
            )
        if not self.fila_celery.startswith("enl."):
            raise ErroValidacaoConfiguracao(
                f"A fila Celery '{self.fila_celery}' deve começar com o prefixo exclusivo 'enl.'."
            )
        if not self.fila_dlq.startswith("enl."):
            raise ErroValidacaoConfiguracao(
                f"A fila DLQ '{self.fila_dlq}' deve começar com o prefixo exclusivo 'enl.'."
            )
        if not self.feeds:
            raise ErroValidacaoConfiguracao("É obrigatório configurar ao menos um feed RSS.")
        if len(self.feeds) > self.capacidade_maxima_feeds:
            raise ErroValidacaoConfiguracao(
                f"Quantidade de feeds ({len(self.feeds)}) excede a capacidade máxima "
                f"({self.capacidade_maxima_feeds})."
            )

        contagem_ids = Counter(feed.identificador for feed in self.feeds)
        duplicados = sorted(
            identificador
            for identificador, total in contagem_ids.items()
            if total > 1
        )
        if duplicados:
            lista_duplicados = ", ".join(duplicados)
            raise ErroValidacaoConfiguracao(
                f"Foram encontrados identificadores de feeds RSS duplicados: {lista_duplicados}."
            )

    def iterar_feeds_elegiveis(self) -> Iterator[ConfiguracaoFeedRss]:
        """Emite de forma lazy os feeds RSS habilitados para ingestão."""
        if not self.habilitado:
            return
        for feed in self.feeds:
            if feed.habilitado:
                yield feed
