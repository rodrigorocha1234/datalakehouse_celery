"""Fábrica tipada da aplicação Celery exclusiva do Enterprise News Lakehouse."""

from dataclasses import dataclass
from pathlib import Path
from typing import Final, final

from enterprise_news.execucao_celery.orquestrador_ingestao import EntradaAgendaBeat
from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao

TAREFA_COLETA_FEED_INDIVIDUAL: Final[str] = "enl.rss.coletar_feed_individual"
TAREFA_DESPACHO_LOTE_FEEDS: Final[str] = "enl.rss.despachar_feeds_elegiveis"


@final
@dataclass(frozen=True)
class ConfiguracaoAplicacaoCelery:
    """Configuração declarativa da aplicação Celery (filas `enl.*`, acks_late e Beat)."""

    nome_aplicacao: str
    fila_padrao: str
    fila_dlq: str
    exchange_dlx: str
    confirmacao_tardia_acks_late: bool
    prefetch_worker: int
    fuso_horario: str
    utc_habilitado: bool
    agenda_beat: dict[str, EntradaAgendaBeat]


@final
@dataclass(frozen=True)
class AplicacaoCeleryLakehouse:
    """Representação tipada e auditável da aplicação Celery e suas tarefas registradas."""

    configuracao: ConfiguracaoAplicacaoCelery
    tarefas_registradas: tuple[str, ...]


def criar_aplicacao_celery_padrao(
    caminho_configuracao_rss: str | Path,
) -> AplicacaoCeleryLakehouse:
    """Constrói a configuração Celery + agenda Beat a partir de `config/g1_rss.yaml`."""
    config_rss = CarregadorConfiguracao.carregar_configuracao_rss(
        Path(caminho_configuracao_rss)
    )
    agenda_beat: dict[str, EntradaAgendaBeat] = {}
    for feed in config_rss.iterar_feeds_elegiveis():
        chave = f"enl_beat_rss_{feed.identificador}"
        agenda_beat[chave] = EntradaAgendaBeat(
            nome_agendamento=chave,
            tarefa=TAREFA_COLETA_FEED_INDIVIDUAL,
            intervalo_segundos=feed.intervalo_minutos * 60,
            fila=config_rss.fila_celery,
            argumentos=(feed.identificador,),
        )

    configuracao = ConfiguracaoAplicacaoCelery(
        nome_aplicacao="enterprise_news_lakehouse",
        fila_padrao=config_rss.fila_celery,
        fila_dlq=config_rss.fila_dlq,
        exchange_dlx=config_rss.exchange_dlx,
        confirmacao_tardia_acks_late=True,
        prefetch_worker=1,
        fuso_horario="America/Sao_Paulo",
        utc_habilitado=True,
        agenda_beat=agenda_beat,
    )
    return AplicacaoCeleryLakehouse(
        configuracao=configuracao,
        tarefas_registradas=(
            TAREFA_COLETA_FEED_INDIVIDUAL,
            TAREFA_DESPACHO_LOTE_FEEDS,
        ),
    )
