"""Parser XML robusto para feeds RSS 2.0 e Atom, restrito ao conteúdo do feed."""

import hashlib
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import final
from xml.etree import ElementTree as ElementTree

from enterprise_news.nucleo_dominio.excecoes_dominio import ErroAnaliseXmlRss
from enterprise_news.persistencia_operacional.modelos_operacionais import (
    NoticiaRssExtraida,
    obter_utc_agora,
)


@final
class AnalisadorXmlRss:
    """Extrai notícias exclusivamente a partir do XML do feed RSS/Atom."""

    @classmethod
    def extrair_noticias(
        cls,
        identificador_feed: str,
        conteudo_xml: str,
    ) -> tuple[NoticiaRssExtraida, ...]:
        """Analisa o XML do feed e retorna todas as notícias presentes no documento."""
        if not conteudo_xml or not conteudo_xml.strip():
            raise ErroAnaliseXmlRss(
                f"Conteúdo XML do feed '{identificador_feed}' está vazio."
            )

        try:
            raiz = ElementTree.fromstring(conteudo_xml.strip())
        except ElementTree.ParseError as erro:
            raise ErroAnaliseXmlRss(
                f"XML inválido no feed '{identificador_feed}': {erro}"
            ) from erro

        tag_raiz = cls._remover_namespace(raiz.tag).lower()
        if tag_raiz == "rss":
            return cls._extrair_itens_rss(identificador_feed, raiz)
        if tag_raiz == "feed":
            return cls._extrair_entradas_atom(identificador_feed, raiz)

        raise ErroAnaliseXmlRss(
            f"Elemento raiz XML não suportado no feed '{identificador_feed}': '{tag_raiz}'."
        )

    @classmethod
    def _extrair_itens_rss(
        cls,
        identificador_feed: str,
        raiz: ElementTree.Element,
    ) -> tuple[NoticiaRssExtraida, ...]:
        canal = raiz.find("channel")
        if canal is None:
            raise ErroAnaliseXmlRss(
                f"Feed RSS '{identificador_feed}' não possui elemento <channel>."
            )

        agora_utc = obter_utc_agora()
        noticias: list[NoticiaRssExtraida] = []
        for item in canal.findall("item"):
            titulo = cls._texto_filho(item, "title")
            link = cls._texto_filho(item, "link")
            if not titulo or not link:
                continue

            guid = cls._texto_filho(item, "guid") or None
            resumo = cls._texto_filho(item, "description")
            categoria = cls._texto_filho(item, "category") or "geral"
            publicado_em = cls._converter_data_utc(cls._texto_filho(item, "pubDate"))
            chave = cls._gerar_chave_deduplicacao(guid, link, titulo)

            noticias.append(
                NoticiaRssExtraida(
                    identificador_feed=identificador_feed,
                    chave_deduplicacao=chave,
                    guid=guid,
                    titulo=titulo,
                    link=link,
                    resumo=resumo,
                    categoria=categoria,
                    publicado_em_utc=publicado_em,
                    coletado_em_utc=agora_utc,
                )
            )
        return tuple(noticias)

    @classmethod
    def _extrair_entradas_atom(
        cls,
        identificador_feed: str,
        raiz: ElementTree.Element,
    ) -> tuple[NoticiaRssExtraida, ...]:
        agora_utc = obter_utc_agora()
        noticias: list[NoticiaRssExtraida] = []
        for elemento in raiz:
            if cls._remover_namespace(elemento.tag).lower() != "entry":
                continue

            titulo = cls._texto_filho_sem_ns(elemento, "title")
            link = cls._extrair_link_atom(elemento)
            if not titulo or not link:
                continue

            guid = cls._texto_filho_sem_ns(elemento, "id") or None
            resumo = cls._texto_filho_sem_ns(elemento, "summary")
            categoria = cls._texto_filho_sem_ns(elemento, "category") or "geral"
            data_texto = (
                cls._texto_filho_sem_ns(elemento, "published")
                or cls._texto_filho_sem_ns(elemento, "updated")
            )
            publicado_em = cls._converter_data_utc(data_texto)
            chave = cls._gerar_chave_deduplicacao(guid, link, titulo)

            noticias.append(
                NoticiaRssExtraida(
                    identificador_feed=identificador_feed,
                    chave_deduplicacao=chave,
                    guid=guid,
                    titulo=titulo,
                    link=link,
                    resumo=resumo,
                    categoria=categoria,
                    publicado_em_utc=publicado_em,
                    coletado_em_utc=agora_utc,
                )
            )
        return tuple(noticias)

    @staticmethod
    def _remover_namespace(tag: str) -> str:
        if "}" in tag:
            return tag.split("}", maxsplit=1)[1]
        return tag

    @staticmethod
    def _texto_filho(elemento: ElementTree.Element, nome_tag: str) -> str:
        filho = elemento.find(nome_tag)
        if filho is None or filho.text is None:
            return ""
        return filho.text.strip()

    @classmethod
    def _texto_filho_sem_ns(cls, elemento: ElementTree.Element, nome_tag: str) -> str:
        for filho in elemento:
            if cls._remover_namespace(filho.tag).lower() == nome_tag.lower():
                return filho.text.strip() if filho.text is not None else ""
        return ""

    @classmethod
    def _extrair_link_atom(cls, entrada: ElementTree.Element) -> str:
        for filho in entrada:
            if cls._remover_namespace(filho.tag).lower() == "link":
                href = filho.attrib.get("href", "").strip()
                if href:
                    return href
                if filho.text and filho.text.strip():
                    return filho.text.strip()
        return ""

    @staticmethod
    def _converter_data_utc(valor_data: str) -> datetime | None:
        if not valor_data:
            return None
        try:
            convertida = parsedate_to_datetime(valor_data)
            if convertida.tzinfo is None:
                return convertida.replace(tzinfo=UTC)
            return convertida.astimezone(UTC)
        except (TypeError, ValueError):
            pass

        try:
            iso = datetime.fromisoformat(valor_data.replace("Z", "+00:00"))
            if iso.tzinfo is None:
                return iso.replace(tzinfo=UTC)
            return iso.astimezone(UTC)
        except ValueError:
            return None

    @staticmethod
    def _gerar_chave_deduplicacao(guid: str | None, link: str, titulo: str) -> str:
        base = guid.strip() if guid and guid.strip() else f"{link.strip()}|{titulo.strip()}"
        return hashlib.sha256(base.encode("utf-8")).hexdigest()
