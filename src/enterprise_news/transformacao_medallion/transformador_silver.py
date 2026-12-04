"""Transformador Bronze → Silver com limpeza editorial, URL canônica, deduplicação e quarentena."""

import html
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, final
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from enterprise_news.armazenamento_bronze.cliente_s3 import (
    ClienteObjectStorageProtocolo,
)
from enterprise_news.gestao_configuracao.configuracao_medallion import (
    ConfiguracaoMedallion,
)
from enterprise_news.nucleo_dominio.excecoes_dominio import (
    ErroDerivaSchema,
    ErroQualidadeDados,
)
from enterprise_news.persistencia_operacional.modelos_operacionais import obter_utc_agora
from enterprise_news.transformacao_medallion.qualidade_expectativas import (
    AvaliadorQualidadeExpectativas,
    RelatorioQualidadeLote,
)
from enterprise_news.transformacao_medallion.schemas_medallion import (
    NoticiaSilver,
    RegistroQuarentenaSilver,
)

REGEX_TAGS_HTML: Final[re.Pattern[str]] = re.compile(r"<[^>]+>")
REGEX_ESPACOS_MULTIPLOS: Final[re.Pattern[str]] = re.compile(r"\s+")
REGEX_BARRAS_DUPLAS: Final[re.Pattern[str]] = re.compile(r"/{2,}")
PARAMETROS_RASTREAMENTO: Final[frozenset[str]] = frozenset(
    {"fbclid", "gclid", "mc_cid", "mc_eid", "ref"}
)


def limpar_texto_editorial(texto: str) -> str:
    """Remove tags HTML, decodifica entidades e normaliza espaços em textos editoriais."""
    sem_tags = REGEX_TAGS_HTML.sub(" ", texto)
    decodificado = html.unescape(sem_tags)
    return REGEX_ESPACOS_MULTIPLOS.sub(" ", decodificado).strip()


def normalizar_url_canonica(
    url: str,
    remover_parametros_rastreamento: bool = True,
) -> str:
    """Normaliza esquema, host, barras duplicadas, fragmentos e parâmetros de rastreamento."""
    partes = urlsplit(url.strip())
    esquema = partes.scheme.lower()
    host = partes.netloc.lower()
    caminho = REGEX_BARRAS_DUPLAS.sub("/", partes.path) if partes.path else "/"

    pares_query = parse_qsl(partes.query, keep_blank_values=False)
    if remover_parametros_rastreamento:
        pares_filtrados = [
            (chave, valor)
            for chave, valor in pares_query
            if not chave.lower().startswith("utm_")
            and chave.lower() not in PARAMETROS_RASTREAMENTO
        ]
    else:
        pares_filtrados = pares_query

    query_limpa = urlencode(pares_filtrados, doseq=True)
    return urlunsplit((esquema, host, caminho, query_limpa, ""))


@final
@dataclass(frozen=True)
class ResultadoTransformacaoSilver:
    """Resultado reconciliado da transformação de um lote Bronze → Silver."""

    id_lote: str
    registros_lidos_bronze: int
    registros_aceitos_silver: int
    registros_deduplicados: int
    registros_quarentenados: int
    noticias_silver: tuple[NoticiaSilver, ...]
    registros_quarentena: tuple[RegistroQuarentenaSilver, ...]
    relatorio_qualidade: RelatorioQualidadeLote
    chaves_parquet_silver: tuple[str, ...]
    chaves_quarentena_silver: tuple[str, ...]


@final
class TransformadorBronzeSilver:
    """Executa validações de schema drift, limpeza, deduplicação e escrita Silver no S3."""

    def __init__(
        self,
        configuracao_medallion: ConfiguracaoMedallion,
        cliente_s3: ClienteObjectStorageProtocolo,
    ) -> None:
        self._config = configuracao_medallion
        self._cliente_s3 = cliente_s3
        self._avaliador = AvaliadorQualidadeExpectativas(
            taxa_minima_aprovacao=configuracao_medallion.taxa_minima_aprovacao_lote,
            regras_ativas=configuracao_medallion.regras_qualidade_ativas,
        )
        self._hashes_processados: set[str] = set()

    def transformar_registros_bronze(
        self,
        id_lote: str,
        registros_bronze: Sequence[Mapping[str, object]],
        momento_processamento_utc: datetime | None = None,
    ) -> ResultadoTransformacaoSilver:
        """Transforma registros Bronze para Silver com reconciliação estrita e quarentena."""
        instante_utc = self._normalizar_utc(momento_processamento_utc)
        campos_obrigatorios = set(self._config.campos_obrigatorios_bronze)

        noticias_aceitas: list[NoticiaSilver] = []
        registros_quarentena: list[RegistroQuarentenaSilver] = []
        deduplicados = 0
        falhas_por_coluna: Counter[str] = Counter()

        for registro in registros_bronze:
            self._validar_schema_drift(registro, campos_obrigatorios)

            dedup_hash = str(registro.get("dedup_hash", "")).strip()
            if dedup_hash and dedup_hash in self._hashes_processados:
                deduplicados += 1
                continue

            noticia_ou_erro = self._converter_ou_quarentenar(
                id_lote=id_lote,
                registro=registro,
                instante_utc=instante_utc,
                falhas_por_coluna=falhas_por_coluna,
            )
            if isinstance(noticia_ou_erro, RegistroQuarentenaSilver):
                registros_quarentena.append(noticia_ou_erro)
            else:
                self._hashes_processados.add(noticia_ou_erro.dedup_hash)
                noticias_aceitas.append(noticia_ou_erro)

        total_avaliados = len(noticias_aceitas) + len(registros_quarentena)
        relatorio_qualidade = self._avaliador.avaliar_lote(
            id_lote=id_lote,
            total_avaliados=total_avaliados,
            total_aprovados=len(noticias_aceitas),
            falhas_por_coluna=dict(falhas_por_coluna),
        )

        data_particao = instante_utc.strftime("%Y-%m-%d")
        chaves_quarentena = self._gravar_quarentena_s3(
            id_lote=id_lote,
            data_particao=data_particao,
            registros_quarentena=tuple(registros_quarentena),
        )

        if not relatorio_qualidade.aprovado:
            raise ErroQualidadeDados(
                f"Qualidade do lote '{id_lote}' reprovada: taxa "
                f"{relatorio_qualidade.taxa_aprovacao:.2%} abaixo do mínimo "
                f"{relatorio_qualidade.taxa_minima_exigida:.2%}."
            )

        chaves_silver = self._gravar_silver_s3(
            id_lote=id_lote,
            data_particao=data_particao,
            noticias_silver=tuple(noticias_aceitas),
        )

        return ResultadoTransformacaoSilver(
            id_lote=id_lote,
            registros_lidos_bronze=len(registros_bronze),
            registros_aceitos_silver=len(noticias_aceitas),
            registros_deduplicados=deduplicados,
            registros_quarentenados=len(registros_quarentena),
            noticias_silver=tuple(noticias_aceitas),
            registros_quarentena=tuple(registros_quarentena),
            relatorio_qualidade=relatorio_qualidade,
            chaves_parquet_silver=chaves_silver,
            chaves_quarentena_silver=chaves_quarentena,
        )

    def _validar_schema_drift(
        self,
        registro: Mapping[str, object],
        campos_obrigatorios: set[str],
    ) -> None:
        chaves_presentes = set(registro.keys())
        ausentes = sorted(campos_obrigatorios - chaves_presentes)
        if ausentes:
            raise ErroDerivaSchema(
                f"Schema drift detectado: campos obrigatórios ausentes: {', '.join(ausentes)}."
            )

        if self._config.bloquear_schema_drift_campos_desconhecidos:
            permitidos = campos_obrigatorios | {"language"}
            inesperados = sorted(chaves_presentes - permitidos)
            if inesperados:
                raise ErroDerivaSchema(
                    "Schema drift detectado: campos inesperados encontrados: "
                    f"{', '.join(inesperados)}."
                )

    def _converter_ou_quarentenar(
        self,
        *,
        id_lote: str,
        registro: Mapping[str, object],
        instante_utc: datetime,
        falhas_por_coluna: Counter[str],
    ) -> NoticiaSilver | RegistroQuarentenaSilver:
        dedup_hash = str(registro.get("dedup_hash", "")).strip()
        feed_id = str(registro.get("feed_id", "")).strip()
        guid = str(registro.get("guid", "")).strip()
        titulo_limpo = limpar_texto_editorial(str(registro.get("title", "")))
        resumo_limpo = limpar_texto_editorial(str(registro.get("summary", "")))
        url_canonica = normalizar_url_canonica(
            str(registro.get("link", "")),
            remover_parametros_rastreamento=self._config.remover_parametros_rastreamento_url,
        )
        categoria = self._extrair_categoria_principal(registro.get("categories"))
        idioma = str(registro.get("language", "pt-BR")).strip() or "pt-BR"

        motivos: list[str] = []
        if not dedup_hash:
            motivos.append("dedup_hash ausente")
            falhas_por_coluna["dedup_hash"] += 1
        if len(titulo_limpo) < self._config.tamanho_minimo_titulo:
            motivos.append(
                f"título menor que {self._config.tamanho_minimo_titulo} caracteres"
            )
            falhas_por_coluna["title"] += 1
        if self._config.exigir_url_https and not url_canonica.startswith("https://"):
            motivos.append("URL não utiliza esquema HTTPS obrigatório")
            falhas_por_coluna["canonical_url"] += 1

        publicado_utc = self._converter_data_utc(str(registro.get("published_at_utc", "")))
        coletado_utc = self._converter_data_utc(str(registro.get("collected_at_utc", "")))
        if publicado_utc is None or coletado_utc is None:
            motivos.append("timestamp UTC inválido")
            falhas_por_coluna["published_at_utc"] += 1

        if motivos or publicado_utc is None or coletado_utc is None:
            return RegistroQuarentenaSilver(
                batch_id=id_lote,
                feed_id=feed_id,
                dedup_hash=dedup_hash,
                motivo_rejeicao="; ".join(motivos),
                registro_bruto_json=json.dumps(
                    {str(k): str(v) for k, v in registro.items()},
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                quarentenado_em_utc=instante_utc,
            )

        return NoticiaSilver(
            dedup_hash=dedup_hash,
            batch_id=id_lote,
            feed_id=feed_id,
            guid=guid,
            title=titulo_limpo,
            canonical_url=url_canonica,
            summary=resumo_limpo,
            primary_category=categoria,
            language_code=idioma,
            published_at_utc=publicado_utc,
            collected_at_utc=coletado_utc,
            processed_at_utc=instante_utc,
        )

    def _gravar_silver_s3(
        self,
        *,
        id_lote: str,
        data_particao: str,
        noticias_silver: tuple[NoticiaSilver, ...],
    ) -> tuple[str, ...]:
        if not noticias_silver:
            return ()

        prefixo = self._config.prefixo_silver.rstrip("/")
        extensao = self._config.formato_arquivos.lower()
        chave = f"{prefixo}/dt={data_particao}/batch={id_lote}/part-00000.{extensao}"
        linhas = [
            {
                "dedup_hash": item.dedup_hash,
                "batch_id": item.batch_id,
                "feed_id": item.feed_id,
                "guid": item.guid,
                "title": item.title,
                "canonical_url": item.canonical_url,
                "summary": item.summary,
                "primary_category": item.primary_category,
                "language_code": item.language_code,
                "published_at_utc": item.published_at_utc.isoformat(),
                "collected_at_utc": item.collected_at_utc.isoformat(),
                "processed_at_utc": item.processed_at_utc.isoformat(),
            }
            for item in noticias_silver
        ]
        conteudo = json.dumps(linhas, ensure_ascii=False, sort_keys=True).encode("utf-8")
        self._cliente_s3.gravar_objeto_idempotente(
            bucket=self._config.bucket_silver,
            chave_objeto=chave,
            conteudo_bytes=conteudo,
            tipo_conteudo="application/octet-stream",
            metadados={"batch_id": id_lote, "layer": "silver", "rows": str(len(linhas))},
        )
        return (chave,)

    def _gravar_quarentena_s3(
        self,
        *,
        id_lote: str,
        data_particao: str,
        registros_quarentena: tuple[RegistroQuarentenaSilver, ...],
    ) -> tuple[str, ...]:
        if not registros_quarentena:
            return ()

        prefixo = self._config.prefixo_quarentena_silver.rstrip("/")
        chave = f"{prefixo}/dt={data_particao}/batch={id_lote}/rejeitados.json"
        linhas = [
            {
                "batch_id": item.batch_id,
                "feed_id": item.feed_id,
                "dedup_hash": item.dedup_hash,
                "motivo_rejeicao": item.motivo_rejeicao,
                "quarentenado_em_utc": item.quarentenado_em_utc.isoformat(),
            }
            for item in registros_quarentena
        ]
        conteudo = json.dumps(linhas, ensure_ascii=False, sort_keys=True).encode("utf-8")
        self._cliente_s3.gravar_objeto_idempotente(
            bucket=self._config.bucket_quarentena,
            chave_objeto=chave,
            conteudo_bytes=conteudo,
            tipo_conteudo="application/json",
            metadados={"batch_id": id_lote, "layer": "silver_quarentena"},
        )
        return (chave,)

    @staticmethod
    def _extrair_categoria_principal(valor: object) -> str:
        if isinstance(valor, list) and valor:
            return str(valor[0]).strip() or "geral"
        if isinstance(valor, str) and valor.strip():
            return valor.strip()
        return "geral"

    @staticmethod
    def _converter_data_utc(valor: str) -> datetime | None:
        if not valor.strip():
            return None
        try:
            convertida = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if convertida.tzinfo is None:
            return convertida.replace(tzinfo=UTC)
        return convertida.astimezone(UTC)

    @staticmethod
    def _normalizar_utc(momento: datetime | None) -> datetime:
        if momento is None:
            return obter_utc_agora()
        if momento.tzinfo is None:
            return momento.replace(tzinfo=UTC)
        return momento.astimezone(UTC)
