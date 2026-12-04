"""Inspetor de Docker Compose e volumes persistentes do Enterprise News Lakehouse."""

from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, final

from enterprise_news.gestao_configuracao.carregador_yaml import CarregadorConfiguracao
from enterprise_news.gestao_configuracao.validadores_yaml import (
    MapaYaml,
    ValorYaml,
    obter_mapa_obrigatorio,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroInspecaoInfraestrutura,
    ErroValidacaoConfiguracao,
)


@final
@dataclass(frozen=True)
class ServicoCompose:
    """Resumo tipado de um serviço declarado no Docker Compose."""

    nome: str
    imagem: str
    perfis: tuple[str, ...]
    portas: tuple[str, ...]
    volumes: tuple[str, ...]
    fuso_horario: str | None
    possui_healthcheck: bool


@final
class InspetorInfraestrutura:
    """Inspeciona o Docker Compose para garantir isolamento e preservação de legado."""

    SERVICOS_LEGADOS_PRESERVADOS: ClassVar[tuple[str, ...]] = (
        "rabbitmq",
        "storage",
        "app",
        "worker_celery_beat",
        "worker_rss_ingestion",
        "worker_rss_processar_noticia",
        "worker_monitoramento",
        "flower",
        "prometheus",
        "grafana",
        "trino",
        "spark-master",
        "spark-worker",
        "pyspark",
    )

    SERVICOS_EXCLUSIVOS_ENL_FUNDACAO: ClassVar[tuple[str, ...]] = (
        "enl_rabbitmq",
        "enl_postgres",
        "enl_storage",
    )

    def __init__(self, caminho_compose: Path, diretorio_raiz: Path) -> None:
        self._caminho_compose = caminho_compose
        self._diretorio_raiz = diretorio_raiz.resolve()

    @property
    def caminho_compose(self) -> Path:
        """Caminho do arquivo Docker Compose inspecionado."""
        return self._caminho_compose

    @property
    def diretorio_raiz(self) -> Path:
        """Diretório raiz resolvido do projeto."""
        return self._diretorio_raiz

    def listar_servicos(self) -> tuple[ServicoCompose, ...]:
        """Carrega e converte todos os serviços declarados no Docker Compose."""
        documento = CarregadorConfiguracao.carregar_mapa_yaml(self._caminho_compose)
        servicos_brutos = obter_mapa_obrigatorio(documento, "services", "compose")

        servicos: list[ServicoCompose] = []
        for nome_servico, definicao in servicos_brutos.items():
            if not isinstance(definicao, dict):
                raise ErroInspecaoInfraestrutura(
                    f"Definição do serviço '{nome_servico}' no Compose não é um mapeamento."
                )
            servicos.append(self._converter_servico(nome_servico, definicao))

        return tuple(servicos)

    def validar_isolamento_compose(self) -> tuple[ServicoCompose, ...]:
        """Valida preservação do legado, isolamento dos serviços `enl_*` e bind mounts."""
        servicos = self.listar_servicos()
        mapa_servicos = {servico.nome: servico for servico in servicos}

        legados_ausentes = [
            nome for nome in self.SERVICOS_LEGADOS_PRESERVADOS if nome not in mapa_servicos
        ]
        if legados_ausentes:
            raise ErroInspecaoInfraestrutura(
                f"Serviços legados ausentes no Compose: {', '.join(legados_ausentes)}."
            )

        exclusivos_ausentes = [
            nome
            for nome in self.SERVICOS_EXCLUSIVOS_ENL_FUNDACAO
            if nome not in mapa_servicos
        ]
        if exclusivos_ausentes:
            raise ErroInspecaoInfraestrutura(
                "Serviços exclusivos enl_fundacao ausentes no Compose: "
                f"{', '.join(exclusivos_ausentes)}."
            )

        for servico in servicos:
            if not servico.nome.startswith("enl_"):
                continue
            self._validar_regras_servico_enl(servico)

        return servicos

    def garantir_diretorios_volumes(
        self,
        caminhos_relativos: tuple[str, ...],
    ) -> tuple[Path, ...]:
        """Cria e valida diretórios de volumes persistentes sob `<raiz>/volumes/enl_*`."""
        pasta_volumes = (self._diretorio_raiz / "volumes").resolve()
        pasta_volumes.mkdir(parents=True, exist_ok=True)

        diretorios_criados: list[Path] = []
        for caminho_bruto in caminhos_relativos:
            candidato = Path(caminho_bruto)
            if candidato.is_absolute():
                raise ErroValidacaoConfiguracao(
                    f"Volume '{caminho_bruto}' deve ser relativo à raiz do projeto."
                )
            destino = (self._diretorio_raiz / candidato).resolve()
            if destino.parent != pasta_volumes or not destino.name.startswith("enl_"):
                raise ErroValidacaoConfiguracao(
                    f"Volume '{caminho_bruto}' deve ficar em './volumes/enl_*' na raiz do projeto."
                )
            destino.mkdir(parents=True, exist_ok=True)
            diretorios_criados.append(destino)

        return tuple(diretorios_criados)

    def _validar_regras_servico_enl(self, servico: ServicoCompose) -> None:
        if servico.fuso_horario != "America/Sao_Paulo":
            raise ErroInspecaoInfraestrutura(
                f"Serviço '{servico.nome}' deve definir TZ=America/Sao_Paulo."
            )
        if not servico.possui_healthcheck:
            raise ErroInspecaoInfraestrutura(
                f"Serviço '{servico.nome}' deve declarar healthcheck."
            )
        for especificacao_volume in servico.volumes:
            origem_host = especificacao_volume.split(":", maxsplit=1)[0]
            if not origem_host.startswith("./volumes/enl_"):
                raise ErroInspecaoInfraestrutura(
                    f"Serviço '{servico.nome}' utiliza volume fora do padrão './volumes/enl_*': "
                    f"'{especificacao_volume}'."
                )

    @classmethod
    def _converter_servico(
        cls,
        nome_servico: str,
        definicao: MapaYaml,
    ) -> ServicoCompose:
        imagem_bruta = definicao.get("image")
        imagem = imagem_bruta if isinstance(imagem_bruta, str) else "build"

        perfis = cls._extrair_lista_strings(definicao.get("profiles"))
        portas = cls._extrair_lista_strings(definicao.get("ports"))
        volumes = cls._extrair_lista_strings(definicao.get("volumes"))
        fuso_horario = cls._extrair_fuso_horario(definicao.get("environment"))
        possui_healthcheck = isinstance(definicao.get("healthcheck"), dict)

        return ServicoCompose(
            nome=nome_servico,
            imagem=imagem,
            perfis=perfis,
            portas=portas,
            volumes=volumes,
            fuso_horario=fuso_horario,
            possui_healthcheck=possui_healthcheck,
        )

    @staticmethod
    def _extrair_lista_strings(valor: ValorYaml) -> tuple[str, ...]:
        if not isinstance(valor, list):
            return ()
        return tuple(str(item) for item in valor if item is not None)

    @staticmethod
    def _extrair_fuso_horario(ambiente: ValorYaml) -> str | None:
        if isinstance(ambiente, dict):
            valor_tz = ambiente.get("TZ")
            return str(valor_tz) if valor_tz is not None else None
        if isinstance(ambiente, list):
            for entrada in ambiente:
                if isinstance(entrada, str) and entrada.startswith("TZ="):
                    return entrada.split("=", maxsplit=1)[1]
        return None
