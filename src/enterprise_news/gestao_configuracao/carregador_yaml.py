"""Carregador seguro de configurações YAML do Enterprise News Lakehouse."""

from pathlib import Path
from typing import final

import yaml

from enterprise_news.gestao_configuracao.configuracao_bronze import (
    ConfiguracaoBronze,
    PoliticaRetencaoBronze,
)
from enterprise_news.gestao_configuracao.configuracao_fundacao import (
    ConfiguracaoArmazenamento,
    ConfiguracaoFilas,
    ConfiguracaoFundacao,
    ConfiguracaoVolumes,
)
from enterprise_news.gestao_configuracao.configuracao_rss import (
    ConfiguracaoFeedRss,
    ConfiguracaoRss,
)
from enterprise_news.gestao_configuracao.validadores_yaml import (
    MapaYaml,
    converter_valor_yaml,
    obter_booleano_obrigatorio,
    obter_booleano_opcional,
    obter_inteiro_obrigatorio,
    obter_inteiro_opcional,
    obter_lista_mapas,
    obter_lista_textos,
    obter_mapa_obrigatorio,
    obter_texto_obrigatorio,
    obter_texto_opcional,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroArquivoConfiguracao,
    ErroValidacaoConfiguracao,
)


@final
class CarregadorConfiguracao:
    """Carrega e valida arquivos YAML sem uso de eval ou tipagem insegura."""

    @staticmethod
    def carregar_mapa_yaml(caminho_arquivo: Path) -> MapaYaml:
        """Lê um arquivo YAML de forma segura e retorna um mapa tipado."""
        if not caminho_arquivo.exists() or not caminho_arquivo.is_file():
            raise ErroArquivoConfiguracao(
                f"Arquivo de configuração não encontrado: '{caminho_arquivo}'."
            )

        try:
            with caminho_arquivo.open("r", encoding="utf-8") as fluxo:
                conteudo_bruto: object = yaml.safe_load(fluxo)
        except OSError as erro:
            raise ErroArquivoConfiguracao(
                f"Não foi possível ler o arquivo de configuração '{caminho_arquivo}'."
            ) from erro
        except yaml.YAMLError as erro:
            raise ErroValidacaoConfiguracao(
                f"Sintaxe YAML inválida em '{caminho_arquivo}': {erro}"
            ) from erro

        valor_tipado = converter_valor_yaml(conteudo_bruto, caminho_arquivo.name)
        if not isinstance(valor_tipado, dict):
            raise ErroValidacaoConfiguracao(
                f"A raiz do arquivo '{caminho_arquivo}' deve ser um mapeamento YAML."
            )
        return valor_tipado

    @classmethod
    def carregar_configuracao_rss(cls, caminho_arquivo: Path) -> ConfiguracaoRss:
        """Carrega e valida a configuração de feeds RSS em `config/g1_rss.yaml`."""
        raiz = cls.carregar_mapa_yaml(caminho_arquivo)
        secao_rss = obter_mapa_obrigatorio(raiz, "rss", "raiz")

        intervalo_padrao = obter_inteiro_obrigatorio(
            secao_rss, "default_interval_minutes", "rss"
        )
        itens_feeds = obter_lista_mapas(secao_rss, "feeds", "rss")

        feeds_validados: list[ConfiguracaoFeedRss] = []
        for indice, item_feed in enumerate(itens_feeds):
            contexto_feed = f"rss.feeds[{indice}]"
            feeds_validados.append(
                ConfiguracaoFeedRss(
                    identificador=obter_texto_obrigatorio(item_feed, "id", contexto_feed),
                    nome=obter_texto_obrigatorio(item_feed, "name", contexto_feed),
                    url=obter_texto_obrigatorio(item_feed, "url", contexto_feed),
                    habilitado=obter_booleano_obrigatorio(
                        item_feed, "enabled", contexto_feed
                    ),
                    categoria=obter_texto_obrigatorio(
                        item_feed, "category", contexto_feed
                    ),
                    idioma=obter_texto_obrigatorio(item_feed, "language", contexto_feed),
                    intervalo_minutos=obter_inteiro_opcional(
                        item_feed,
                        "interval_minutes",
                        intervalo_padrao,
                        contexto_feed,
                    ),
                )
            )

        return ConfiguracaoRss(
            fonte=obter_texto_obrigatorio(secao_rss, "source", "rss"),
            habilitado=obter_booleano_obrigatorio(secao_rss, "enabled", "rss"),
            intervalo_padrao_minutos=intervalo_padrao,
            tempo_limite_segundos=obter_inteiro_obrigatorio(
                secao_rss, "request_timeout_seconds", "rss"
            ),
            maximo_tentativas=obter_inteiro_obrigatorio(secao_rss, "max_retries", "rss"),
            recuo_tentativa_segundos=obter_inteiro_obrigatorio(
                secao_rss, "retry_backoff_seconds", "rss"
            ),
            fila_celery=obter_texto_obrigatorio(secao_rss, "queue", "rss"),
            feeds=tuple(feeds_validados),
            recuo_maximo_segundos=obter_inteiro_opcional(
                secao_rss, "retry_backoff_max_seconds", 300, "rss"
            ),
            jitter_tentativa=obter_booleano_opcional(
                secao_rss, "retry_jitter", True, "rss"
            ),
            limite_requisicoes_por_minuto=obter_inteiro_opcional(
                secao_rss, "rate_limit_requests_per_minute", 30, "rss"
            ),
            capacidade_maxima_feeds=obter_inteiro_opcional(
                secao_rss, "max_feeds_capacity", 100, "rss"
            ),
            agente_usuario=obter_texto_opcional(
                secao_rss,
                "user_agent",
                "EnterpriseNewsLakehouse/0.1 (+https://g1.globo.com)",
                "rss",
            ),
            fila_dlq=obter_texto_opcional(secao_rss, "dlq_queue", "enl.ops.dlq", "rss"),
            exchange_dlx=obter_texto_opcional(secao_rss, "dlx_exchange", "enl.dlx", "rss"),
            ttl_bloqueio_segundos=obter_inteiro_opcional(
                secao_rss, "lock_ttl_seconds", 300, "rss"
            ),
        )

    @classmethod
    def carregar_configuracao_fundacao(
        cls,
        caminho_arquivo: Path,
    ) -> ConfiguracaoFundacao:
        """Carrega e valida a configuração de fundação em `config/fundacao_lakehouse.yaml`."""
        raiz = cls.carregar_mapa_yaml(caminho_arquivo)
        projeto = obter_mapa_obrigatorio(raiz, "projeto", "raiz")
        isolamento = obter_mapa_obrigatorio(raiz, "isolamento", "raiz")
        armazenamento = obter_mapa_obrigatorio(raiz, "armazenamento_objetos", "raiz")
        filas = obter_mapa_obrigatorio(raiz, "filas_celery", "raiz")

        volumes = ConfiguracaoVolumes(
            raiz_volumes=obter_texto_obrigatorio(projeto, "raiz_volumes", "projeto"),
            prefixo_volumes=obter_texto_obrigatorio(
                isolamento, "prefixo_volumes", "isolamento"
            ),
            diretorios_obrigatorios=obter_lista_textos(
                raiz, "volumes_obrigatorios", "raiz"
            ),
        )

        config_armazenamento = ConfiguracaoArmazenamento(
            endpoint_interno=obter_texto_obrigatorio(
                armazenamento, "endpoint_interno", "armazenamento_objetos"
            ),
            regiao=obter_texto_obrigatorio(
                armazenamento, "regiao", "armazenamento_objetos"
            ),
            bucket_bronze=obter_texto_obrigatorio(
                armazenamento, "bucket_bronze", "armazenamento_objetos"
            ),
            bucket_silver=obter_texto_obrigatorio(
                armazenamento, "bucket_silver", "armazenamento_objetos"
            ),
            bucket_gold=obter_texto_obrigatorio(
                armazenamento, "bucket_gold", "armazenamento_objetos"
            ),
            bucket_quarentena=obter_texto_obrigatorio(
                armazenamento, "bucket_quarentena", "armazenamento_objetos"
            ),
        )

        config_filas = ConfiguracaoFilas(
            fila_ingestao=obter_texto_obrigatorio(filas, "fila_ingestao", "filas_celery"),
            fila_bronze=obter_texto_obrigatorio(filas, "fila_bronze", "filas_celery"),
            fila_silver=obter_texto_obrigatorio(filas, "fila_silver", "filas_celery"),
            fila_gold=obter_texto_obrigatorio(filas, "fila_gold", "filas_celery"),
            fila_monitoramento=obter_texto_obrigatorio(
                filas, "fila_monitoramento", "filas_celery"
            ),
            fila_dlq=obter_texto_obrigatorio(filas, "fila_dlq", "filas_celery"),
        )

        return ConfiguracaoFundacao(
            nome_projeto=obter_texto_obrigatorio(projeto, "nome", "projeto"),
            ambiente=obter_texto_obrigatorio(projeto, "ambiente", "projeto"),
            fuso_horario_servicos=obter_texto_obrigatorio(
                projeto, "fuso_horario_servicos", "projeto"
            ),
            fuso_horario_analitico=obter_texto_obrigatorio(
                projeto, "fuso_horario_analitico", "projeto"
            ),
            prefixo_filas=obter_texto_obrigatorio(
                isolamento, "prefixo_filas", "isolamento"
            ),
            prefixo_servicos=obter_texto_obrigatorio(
                isolamento, "prefixo_servicos", "isolamento"
            ),
            vhost_rabbitmq=obter_texto_obrigatorio(
                isolamento, "vhost_rabbitmq", "isolamento"
            ),
            rede_docker=obter_texto_obrigatorio(
                isolamento, "rede_docker", "isolamento"
            ),
            configuracao_volumes=volumes,
            armazenamento_objetos=config_armazenamento,
            filas_celery=config_filas,
        )

    @classmethod
    def carregar_configuracao_bronze(
        cls,
        caminho_arquivo: Path,
    ) -> ConfiguracaoBronze:
        """Carrega e valida a configuração da Camada Bronze em `config/camada_bronze.yaml`."""
        raiz = cls.carregar_mapa_yaml(caminho_arquivo)
        secao_bronze = obter_mapa_obrigatorio(raiz, "bronze", "raiz")
        armazenamento = obter_mapa_obrigatorio(
            secao_bronze, "armazenamento_s3", "bronze"
        )
        retencao = obter_mapa_obrigatorio(secao_bronze, "retencao", "bronze")
        resiliencia = obter_mapa_obrigatorio(secao_bronze, "resiliencia", "bronze")

        politica_retencao = PoliticaRetencaoBronze(
            dias_retencao_payload_bruto=obter_inteiro_obrigatorio(
                retencao, "dias_retencao_payload_bruto", "bronze.retencao"
            ),
            dias_retencao_quarentena=obter_inteiro_obrigatorio(
                retencao, "dias_retencao_quarentena", "bronze.retencao"
            ),
            dias_retencao_checkpoints_sql=obter_inteiro_obrigatorio(
                retencao, "dias_retencao_checkpoints_sql", "bronze.retencao"
            ),
            politica_imutabilidade=obter_texto_obrigatorio(
                retencao, "politica_imutabilidade", "bronze.retencao"
            ),
        )

        return ConfiguracaoBronze(
            endpoint_url=obter_texto_obrigatorio(
                armazenamento, "endpoint_url", "bronze.armazenamento_s3"
            ),
            regiao=obter_texto_obrigatorio(
                armazenamento, "regiao", "bronze.armazenamento_s3"
            ),
            bucket_bronze=obter_texto_obrigatorio(
                armazenamento, "bucket_bronze", "bronze.armazenamento_s3"
            ),
            bucket_quarentena=obter_texto_obrigatorio(
                armazenamento, "bucket_quarentena", "bronze.armazenamento_s3"
            ),
            prefixo_objetos_bronze=obter_texto_obrigatorio(
                armazenamento, "prefixo_objetos_bronze", "bronze.armazenamento_s3"
            ),
            prefixo_objetos_quarentena=obter_texto_obrigatorio(
                armazenamento, "prefixo_objetos_quarentena", "bronze.armazenamento_s3"
            ),
            forcar_path_style=obter_booleano_obrigatorio(
                armazenamento, "forcar_path_style", "bronze.armazenamento_s3"
            ),
            politica_retencao=politica_retencao,
            permitir_replay_lote_parcial=obter_booleano_obrigatorio(
                resiliencia, "permitir_replay_lote_parcial", "bronze.resiliencia"
            ),
            quarentenar_payload_invalido=obter_booleano_obrigatorio(
                resiliencia, "quarentenar_payload_invalido", "bronze.resiliencia"
            ),
            validar_checksum_sha256=obter_booleano_obrigatorio(
                resiliencia, "validar_checksum_sha256", "bronze.resiliencia"
            ),
        )
