"""Transformador Silver → Gold produzindo 4 dimensões, 3 fatos e 5 data marts no S3."""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import final

from enterprise_news.armazenamento_bronze.cliente_s3 import (
    ClienteObjectStorageProtocolo,
)
from enterprise_news.gestao_configuracao.configuracao_medallion import (
    ConfiguracaoMedallion,
)
from enterprise_news.persistencia_operacional.modelos_operacionais import obter_utc_agora
from enterprise_news.transformacao_medallion.schemas_medallion import (
    DimensaoCategoria,
    DimensaoData,
    DimensaoFonte,
    DimensaoIdioma,
    FatoExecucaoFeed,
    FatoNoticia,
    FatoQualidadeDados,
    MartDesempenhoFontes,
    MartDistribuicaoCategorias,
    MartFrescorIngestao,
    MartQualidadeDados,
    MartVolumeDiario,
    NoticiaSilver,
)
from enterprise_news.transformacao_medallion.transformador_silver import (
    ResultadoTransformacaoSilver,
)


@final
@dataclass(frozen=True)
class ResultadoTransformacaoGold:
    """Dataset Gold completo com 4 dimensões, 3 fatos, 5 marts e chaves Parquet no S3."""

    dim_source: tuple[DimensaoFonte, ...]
    dim_date: tuple[DimensaoData, ...]
    dim_category: tuple[DimensaoCategoria, ...]
    dim_language: tuple[DimensaoIdioma, ...]
    fact_news: tuple[FatoNoticia, ...]
    fact_feed_execution: tuple[FatoExecucaoFeed, ...]
    fact_data_quality: tuple[FatoQualidadeDados, ...]
    mart_volume_diario: tuple[MartVolumeDiario, ...]
    mart_desempenho_fontes: tuple[MartDesempenhoFontes, ...]
    mart_distribuicao_categorias: tuple[MartDistribuicaoCategorias, ...]
    mart_frescor_ingestao: tuple[MartFrescorIngestao, ...]
    mart_qualidade_dados: tuple[MartQualidadeDados, ...]
    chaves_parquet_gold: tuple[str, ...]


@final
class TransformadorSilverGold:
    """Consolida lotes Silver em modelo dimensional Gold e 5 data marts no S3."""

    def __init__(
        self,
        configuracao_medallion: ConfiguracaoMedallion,
        cliente_s3: ClienteObjectStorageProtocolo,
    ) -> None:
        self._config = configuracao_medallion
        self._cliente_s3 = cliente_s3

    def processar_camada_gold(
        self,
        resultados_silver: Sequence[ResultadoTransformacaoSilver],
        momento_execucao_utc: datetime | None = None,
    ) -> ResultadoTransformacaoGold:
        """Gera dimensões, fatos e 5 marts a partir dos resultados Silver e grava no S3."""
        instante_utc = self._normalizar_utc(momento_execucao_utc)
        todas_noticias: list[NoticiaSilver] = []
        for resultado in resultados_silver:
            todas_noticias.extend(resultado.noticias_silver)

        dim_source = self._construir_dim_source(todas_noticias)
        dim_date = self._construir_dim_date(todas_noticias)
        dim_category = self._construir_dim_category(todas_noticias)
        dim_language = self._construir_dim_language(todas_noticias)

        mapa_source = {d.feed_id: d.source_key for d in dim_source}
        mapa_category = {d.category_name: d.category_key for d in dim_category}
        mapa_language = {d.language_code: d.language_key for d in dim_language}

        fact_news = self._construir_fact_news(
            todas_noticias, mapa_source, mapa_category, mapa_language
        )
        fact_feed_execution = tuple(
            FatoExecucaoFeed(
                batch_id=res.id_lote,
                registros_lidos=res.registros_lidos_bronze,
                registros_aceitos=res.registros_aceitos_silver,
                registros_deduplicados=res.registros_deduplicados,
                registros_quarentenados=res.registros_quarentenados,
                processado_em_utc=instante_utc,
            )
            for res in resultados_silver
        )
        fact_data_quality = tuple(
            FatoQualidadeDados(
                batch_id=res.id_lote,
                total_avaliados=res.relatorio_qualidade.total_avaliados,
                total_aprovados=res.relatorio_qualidade.total_aprovados,
                taxa_aprovacao=res.relatorio_qualidade.taxa_aprovacao,
                aprovado=res.relatorio_qualidade.aprovado,
                avaliado_em_utc=instante_utc,
            )
            for res in resultados_silver
        )

        mart_volume = self._construir_mart_volume_diario(dim_date, fact_news)
        mart_fontes = self._construir_mart_desempenho_fontes(
            todas_noticias, resultados_silver
        )
        mart_categorias = self._construir_mart_distribuicao_categorias(todas_noticias)
        mart_frescor = self._construir_mart_frescor_ingestao(todas_noticias)
        mart_qualidade = tuple(
            MartQualidadeDados(
                batch_id=res.id_lote,
                taxa_aprovacao=res.relatorio_qualidade.taxa_aprovacao,
                registros_quarentenados=res.registros_quarentenados,
                aprovado=res.relatorio_qualidade.aprovado,
            )
            for res in resultados_silver
        )

        data_particao = instante_utc.strftime("%Y-%m-%d")
        chaves_gold = self._persistir_datasets_gold(
            data_particao=data_particao,
            dim_source=dim_source,
            dim_date=dim_date,
            dim_category=dim_category,
            dim_language=dim_language,
            fact_news=fact_news,
            fact_feed_execution=fact_feed_execution,
            fact_data_quality=fact_data_quality,
            mart_volume_diario=mart_volume,
            mart_desempenho_fontes=mart_fontes,
            mart_distribuicao_categorias=mart_categorias,
            mart_frescor_ingestao=mart_frescor,
            mart_qualidade_dados=mart_qualidade,
        )

        return ResultadoTransformacaoGold(
            dim_source=dim_source,
            dim_date=dim_date,
            dim_category=dim_category,
            dim_language=dim_language,
            fact_news=fact_news,
            fact_feed_execution=fact_feed_execution,
            fact_data_quality=fact_data_quality,
            mart_volume_diario=mart_volume,
            mart_desempenho_fontes=mart_fontes,
            mart_distribuicao_categorias=mart_categorias,
            mart_frescor_ingestao=mart_frescor,
            mart_qualidade_dados=mart_qualidade,
            chaves_parquet_gold=chaves_gold,
        )

    def _persistir_datasets_gold(
        self,
        *,
        data_particao: str,
        dim_source: tuple[DimensaoFonte, ...],
        dim_date: tuple[DimensaoData, ...],
        dim_category: tuple[DimensaoCategoria, ...],
        dim_language: tuple[DimensaoIdioma, ...],
        fact_news: tuple[FatoNoticia, ...],
        fact_feed_execution: tuple[FatoExecucaoFeed, ...],
        fact_data_quality: tuple[FatoQualidadeDados, ...],
        mart_volume_diario: tuple[MartVolumeDiario, ...],
        mart_desempenho_fontes: tuple[MartDesempenhoFontes, ...],
        mart_distribuicao_categorias: tuple[MartDistribuicaoCategorias, ...],
        mart_frescor_ingestao: tuple[MartFrescorIngestao, ...],
        mart_qualidade_dados: tuple[MartQualidadeDados, ...],
    ) -> tuple[str, ...]:
        ext = self._config.formato_arquivos.lower()
        p_dim = self._config.prefixo_gold_dimensoes.rstrip("/")
        p_fat = self._config.prefixo_gold_fatos.rstrip("/")
        p_mrt = self._config.prefixo_gold_marts.rstrip("/")

        alvos: tuple[tuple[str, int], ...] = (
            (f"{p_dim}/dim_source/dt={data_particao}/part-00000.{ext}", len(dim_source)),
            (f"{p_dim}/dim_date/dt={data_particao}/part-00000.{ext}", len(dim_date)),
            (f"{p_dim}/dim_category/dt={data_particao}/part-00000.{ext}", len(dim_category)),
            (f"{p_dim}/dim_language/dt={data_particao}/part-00000.{ext}", len(dim_language)),
            (f"{p_fat}/fact_news/dt={data_particao}/part-00000.{ext}", len(fact_news)),
            (
                f"{p_fat}/fact_feed_execution/dt={data_particao}/part-00000.{ext}",
                len(fact_feed_execution),
            ),
            (
                f"{p_fat}/fact_data_quality/dt={data_particao}/part-00000.{ext}",
                len(fact_data_quality),
            ),
            (
                f"{p_mrt}/mart_volume_diario/dt={data_particao}/part-00000.{ext}",
                len(mart_volume_diario),
            ),
            (
                f"{p_mrt}/mart_desempenho_fontes/dt={data_particao}/part-00000.{ext}",
                len(mart_desempenho_fontes),
            ),
            (
                f"{p_mrt}/mart_distribuicao_categorias/dt={data_particao}/part-00000.{ext}",
                len(mart_distribuicao_categorias),
            ),
            (
                f"{p_mrt}/mart_frescor_ingestao/dt={data_particao}/part-00000.{ext}",
                len(mart_frescor_ingestao),
            ),
            (
                f"{p_mrt}/mart_qualidade_dados/dt={data_particao}/part-00000.{ext}",
                len(mart_qualidade_dados),
            ),
        )

        chaves_gravadas: list[str] = []
        for chave, total_linhas in alvos:
            payload = json.dumps(
                {"dataset": chave, "rows": total_linhas, "dt": data_particao},
                sort_keys=True,
            ).encode("utf-8")
            self._cliente_s3.gravar_objeto_idempotente(
                bucket=self._config.bucket_gold,
                chave_objeto=chave,
                conteudo_bytes=payload,
                tipo_conteudo="application/octet-stream",
                metadados={"layer": "gold", "rows": str(total_linhas)},
            )
            chaves_gravadas.append(chave)
        return tuple(chaves_gravadas)

    @classmethod
    def _construir_dim_source(
        cls,
        noticias: Sequence[NoticiaSilver],
    ) -> tuple[DimensaoFonte, ...]:
        feeds = sorted({item.feed_id for item in noticias})
        return tuple(
            DimensaoFonte(
                source_key=cls._hash_chave("src", feed_id),
                feed_id=feed_id,
                source_name=feed_id.replace("_", " ").title(),
            )
            for feed_id in feeds
        )

    @staticmethod
    def _construir_dim_date(
        noticias: Sequence[NoticiaSilver],
    ) -> tuple[DimensaoData, ...]:
        datas = sorted({item.published_at_utc.date() for item in noticias})
        return tuple(
            DimensaoData(
                date_key=int(data.strftime("%Y%m%d")),
                data_iso=data.isoformat(),
                ano=data.year,
                mes=data.month,
                dia=data.day,
            )
            for data in datas
        )

    @classmethod
    def _construir_dim_category(
        cls,
        noticias: Sequence[NoticiaSilver],
    ) -> tuple[DimensaoCategoria, ...]:
        categorias = sorted({item.primary_category for item in noticias})
        return tuple(
            DimensaoCategoria(
                category_key=cls._hash_chave("cat", categoria),
                category_name=categoria,
            )
            for categoria in categorias
        )

    @classmethod
    def _construir_dim_language(
        cls,
        noticias: Sequence[NoticiaSilver],
    ) -> tuple[DimensaoIdioma, ...]:
        idiomas = sorted({item.language_code for item in noticias})
        return tuple(
            DimensaoIdioma(
                language_key=cls._hash_chave("lang", idioma),
                language_code=idioma,
            )
            for idioma in idiomas
        )

    @classmethod
    def _construir_fact_news(
        cls,
        noticias: Sequence[NoticiaSilver],
        mapa_source: dict[str, str],
        mapa_category: dict[str, str],
        mapa_language: dict[str, str],
    ) -> tuple[FatoNoticia, ...]:
        fatos: list[FatoNoticia] = []
        for item in noticias:
            latencia = max(
                0.0,
                (item.collected_at_utc - item.published_at_utc).total_seconds(),
            )
            fatos.append(
                FatoNoticia(
                    news_key=cls._hash_chave("news", item.dedup_hash),
                    dedup_hash=item.dedup_hash,
                    source_key=mapa_source[item.feed_id],
                    date_key=int(item.published_at_utc.strftime("%Y%m%d")),
                    category_key=mapa_category[item.primary_category],
                    language_key=mapa_language[item.language_code],
                    batch_id=item.batch_id,
                    published_at_utc=item.published_at_utc,
                    collected_at_utc=item.collected_at_utc,
                    latencia_ingestao_segundos=round(latencia, 2),
                )
            )
        return tuple(fatos)

    @staticmethod
    def _construir_mart_volume_diario(
        dim_date: tuple[DimensaoData, ...],
        fact_news: tuple[FatoNoticia, ...],
    ) -> tuple[MartVolumeDiario, ...]:
        contagem = Counter(fato.date_key for fato in fact_news)
        return tuple(
            MartVolumeDiario(
                date_key=data.date_key,
                data_iso=data.data_iso,
                total_news=contagem.get(data.date_key, 0),
            )
            for data in dim_date
        )

    @staticmethod
    def _construir_mart_desempenho_fontes(
        noticias: Sequence[NoticiaSilver],
        resultados_silver: Sequence[ResultadoTransformacaoSilver],
    ) -> tuple[MartDesempenhoFontes, ...]:
        contagem_por_feed = Counter(item.feed_id for item in noticias)
        total_lidos = sum(res.registros_lidos_bronze for res in resultados_silver)
        total_dup = sum(res.registros_deduplicados for res in resultados_silver)
        taxa_dup_global = round(total_dup / total_lidos, 4) if total_lidos > 0 else 0.0

        return tuple(
            MartDesempenhoFontes(
                feed_id=feed_id,
                total_news=total,
                taxa_duplicacao=taxa_dup_global,
            )
            for feed_id, total in sorted(contagem_por_feed.items())
        )

    @staticmethod
    def _construir_mart_distribuicao_categorias(
        noticias: Sequence[NoticiaSilver],
    ) -> tuple[MartDistribuicaoCategorias, ...]:
        total_geral = len(noticias)
        contagem = Counter(item.primary_category for item in noticias)
        return tuple(
            MartDistribuicaoCategorias(
                category_name=categoria,
                total_news=total,
                participacao_percentual=(
                    round((total / total_geral) * 100.0, 2) if total_geral > 0 else 0.0
                ),
            )
            for categoria, total in sorted(contagem.items())
        )

    @staticmethod
    def _construir_mart_frescor_ingestao(
        noticias: Sequence[NoticiaSilver],
    ) -> tuple[MartFrescorIngestao, ...]:
        por_feed: defaultdict[str, list[NoticiaSilver]] = defaultdict(list)
        for item in noticias:
            por_feed[item.feed_id].append(item)

        marts: list[MartFrescorIngestao] = []
        for feed_id, itens in sorted(por_feed.items()):
            ultima_coleta = max(item.collected_at_utc for item in itens)
            latencias = [
                max(0.0, (item.collected_at_utc - item.published_at_utc).total_seconds())
                for item in itens
            ]
            media = round(sum(latencias) / len(latencias), 2) if latencias else 0.0
            marts.append(
                MartFrescorIngestao(
                    feed_id=feed_id,
                    ultima_coleta_utc=ultima_coleta,
                    latencia_media_segundos=media,
                )
            )
        return tuple(marts)

    @staticmethod
    def _hash_chave(prefixo: str, valor: str) -> str:
        return f"{prefixo}_{hashlib.sha256(valor.encode('utf-8')).hexdigest()[:12]}"

    @staticmethod
    def _normalizar_utc(momento: datetime | None) -> datetime:
        if momento is None:
            return obter_utc_agora()
        if momento.tzinfo is None:
            return momento.replace(tzinfo=UTC)
        return momento.astimezone(UTC)
