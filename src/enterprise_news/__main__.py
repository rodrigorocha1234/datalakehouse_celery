"""Interface de linha de comando (CLI) oficial do Enterprise News Lakehouse."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.inspetor_compose import InspetorInfraestrutura
from enterprise_news.validacao_escala.simulador_escala import SimuladorEscalaFeeds
from enterprise_news.validacao_escala.validador_ponta import ValidadorPontaAPonta


def executar_cli(
    argumentos: Sequence[str] | None = None,
    diretorio_raiz: Path | None = None,
) -> tuple[int, dict[str, object]]:
    """Executa subcomandos operacionais do Lakehouse e retorna `(codigo_saida, relatorio)`."""
    raiz = (
        diretorio_raiz.resolve()
        if diretorio_raiz is not None
        else Path.cwd().resolve()
    )
    analisador = argparse.ArgumentParser(
        prog="enterprise_news",
        description="CLI oficial do Enterprise News Lakehouse",
    )
    subcomandos = analisador.add_subparsers(dest="comando", required=True)

    subcomandos.add_parser(
        "inspecionar-fundacao",
        help="Valida Docker Compose, isolamento enl_* e volumes ./volumes/enl_*",
    )
    parser_escala = subcomandos.add_parser(
        "simular-escala",
        help="Executa simulação de escala com N feeds RSS",
    )
    parser_escala.add_argument(
        "--feeds",
        type=int,
        default=100,
        help="Quantidade de feeds RSS a simular (padrão: 100)",
    )
    subcomandos.add_parser(
        "validar-e2e",
        help="Executa validação ponta a ponta RSS → Bronze → Silver → Gold → Trino → Superset",
    )

    opcoes = analisador.parse_args(list(argumentos) if argumentos is not None else None)
    comando = str(opcoes.comando)

    if comando == "inspecionar-fundacao":
        config_fund = CarregadorConfiguracao.carregar_configuracao_fundacao(
            raiz / "config" / "fundacao_lakehouse.yaml"
        )
        inspetor = InspetorInfraestrutura(
            caminho_compose=raiz / "docker-compose.yaml",
            diretorio_raiz=raiz,
        )
        servicos = inspetor.validar_isolamento_compose()
        volumes = inspetor.garantir_diretorios_volumes(
            config_fund.configuracao_volumes.diretorios_obrigatorios
        )
        return (
            0,
            {
                "status": "OK",
                "total_servicos_compose": len(servicos),
                "total_volumes_garantidos": len(volumes),
            },
        )

    if comando == "simular-escala":
        quantidade = int(opcoes.feeds)
        relatorio, _ = SimuladorEscalaFeeds.executar_simulacao_cem_feeds(quantidade)
        return (
            0,
            {
                "status": "OK",
                "total_feeds_elegiveis": relatorio.total_feeds_elegiveis,
                "feeds_sucesso_200": relatorio.feeds_sucesso_200,
                "feeds_nao_modificados_304": relatorio.feeds_nao_modificados_304,
                "feeds_encaminhados_dlq": relatorio.feeds_encaminhados_dlq,
                "throughput_feeds_por_segundo": relatorio.throughput_feeds_por_segundo,
            },
        )

    if comando == "validar-e2e":
        validador = ValidadorPontaAPonta(raiz)
        entrega = validador.executar_validacao_completa()
        return (
            0 if entrega.aprovado_ponta_a_ponta else 1,
            {
                "status": "OK" if entrega.aprovado_ponta_a_ponta else "FALHA",
                "aprovado_ponta_a_ponta": entrega.aprovado_ponta_a_ponta,
                "total_feeds_simulados": entrega.relatorio_cem_feeds.total_feeds_elegiveis,
                "modelos_dbt_materializados": len(
                    entrega.relatorio_dbt_trino.modelos_materializados
                ),
                "dashboards_superset_validados": len(
                    entrega.relatorio_superset.cards_validados
                ),
            },
        )

    return 2, {"status": "ERRO", "mensagem": f"Comando desconhecido: {comando}"}


def main() -> None:
    """Ponto de entrada para `python -m enterprise_news`."""
    codigo, relatorio = executar_cli(sys.argv[1:])
    print(json.dumps(relatorio, ensure_ascii=False, indent=2))
    sys.exit(codigo)


if __name__ == "__main__":
    main()
