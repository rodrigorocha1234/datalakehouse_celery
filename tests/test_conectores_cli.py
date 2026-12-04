"""Testes automatizados dos conectores reais (boto3 S3, PostgreSQL DB-API, Celery App e CLI)."""

import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from enterprise_news import (
    ClienteObjectStorageBoto3S3,
    ConfiguracaoConexaoPostgres,
    NoticiaRssColetada,
    RegistroMensagemDlq,
    RepositorioOperacionalPostgres,
    StatusExecucaoFeed,
    criar_aplicacao_celery_padrao,
)
from enterprise_news.__main__ import executar_cli

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


class _CorpoStreamingSimulado:
    def __init__(self, dados: bytes) -> None:
        self._dados = dados

    def read(self) -> bytes:
        return self._dados


class _ClienteBoto3Simulado:
    """Implementa ProtocoloClienteBaixoNivelBoto3 para testar ClienteObjectStorageBoto3S3."""

    def __init__(self) -> None:
        self.buckets: set[str] = set()
        self.objetos: dict[tuple[str, str], tuple[bytes, str, dict[str, str]]] = {}

    def head_bucket(self, *, Bucket: str) -> Mapping[str, object]:
        if Bucket not in self.buckets:
            raise RuntimeError(f"Bucket '{Bucket}' não existe.")
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def create_bucket(self, *, Bucket: str) -> Mapping[str, object]:
        self.buckets.add(Bucket)
        return {"Location": f"/{Bucket}"}

    def head_object(self, *, Bucket: str, Key: str) -> Mapping[str, object]:
        if (Bucket, Key) not in self.objetos:
            raise RuntimeError("404 Not Found")
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def put_object(
        self,
        *,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str,
        Metadata: Mapping[str, str],
    ) -> Mapping[str, object]:
        self.objetos[(Bucket, Key)] = (Body, ContentType, dict(Metadata))
        return {"ETag": '"etag-boto3"'}

    def get_object(self, *, Bucket: str, Key: str) -> Mapping[str, object]:
        if (Bucket, Key) not in self.objetos:
            raise RuntimeError("NoSuchKey")
        dados, tipo, meta = self.objetos[(Bucket, Key)]
        return {
            "Body": _CorpoStreamingSimulado(dados),
            "ContentType": tipo,
            "Metadata": meta,
        }

    def list_objects_v2(
        self,
        *,
        Bucket: str,
        Prefix: str,
    ) -> Mapping[str, object]:
        itens = [
            {"Key": chave}
            for (b, chave) in self.objetos
            if b == Bucket and chave.startswith(Prefix)
        ]
        return {"Contents": itens}


class _CursorPostgresAdaptadoSqlite:
    """Traduz placeholders '%s' do psycopg para '?' do SQLite mantendo contrato DB-API 2.0."""

    def __init__(self, cursor_sqlite: sqlite3.Cursor) -> None:
        self._cur = cursor_sqlite

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def execute(self, consulta: str, parametros: Sequence[object] = ()) -> object:
        sql_traduzido = consulta.replace("%s", "?")
        return self._cur.execute(sql_traduzido, tuple(parametros))

    def fetchone(self) -> Sequence[object] | None:
        linha = self._cur.fetchone()
        return tuple(linha) if linha is not None else None

    def fetchall(self) -> Sequence[Sequence[object]]:
        return [tuple(linha) for linha in self._cur.fetchall()]


class _ConexaoPostgresAdaptadaSqlite:
    def __init__(self) -> None:
        self._conn = sqlite3.connect(":memory:")

    def cursor(self) -> _CursorPostgresAdaptadoSqlite:
        return _CursorPostgresAdaptadoSqlite(self._conn.cursor())

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


def test_adaptador_boto3_s3_idempotente_e_criacao_bucket() -> None:
    boto_fake = _ClienteBoto3Simulado()
    cliente = ClienteObjectStorageBoto3S3(
        endpoint_url="http://enl_storage:9000",
        cliente_boto3=boto_fake,
    )

    assert cliente.garantir_bucket("enl-bronze") is True
    assert cliente.garantir_bucket("enl-bronze") is False

    obj_1, criado_1 = cliente.gravar_objeto_idempotente(
        bucket="enl-bronze",
        chave_objeto="bronze/g1_rss/lote_1.json",
        conteudo_bytes=b'{"teste": 1}',
        tipo_conteudo="application/json",
        metadados={"feed_id": "g1_principal"},
    )
    assert criado_1 is True
    assert obj_1.bucket == "enl-bronze"

    # 2º PUT idêntico é ignorado por idempotência SHA-256
    obj_2, criado_2 = cliente.gravar_objeto_idempotente(
        bucket="enl-bronze",
        chave_objeto="bronze/g1_rss/lote_1.json",
        conteudo_bytes=b'{"teste": 1}',
        tipo_conteudo="application/json",
        metadados={"feed_id": "g1_principal"},
    )
    assert criado_2 is False
    assert obj_2.checksum_sha256 == obj_1.checksum_sha256
    assert cliente.listar_chaves_prefixo("enl-bronze", "bronze/") == (
        "bronze/g1_rss/lote_1.json",
    )


def test_repositorio_operacional_postgres_dbapi_completo() -> None:
    cfg_pg = ConfiguracaoConexaoPostgres.carregar_do_ambiente()
    assert "dbname=enl_operacional" in cfg_pg.gerar_dsn_libpq()

    repo = RepositorioOperacionalPostgres.conectar_psycopg(
        config=cfg_pg,
        fabrica_conexao=lambda _dsn: _ConexaoPostgresAdaptadaSqlite(),
    )

    assert repo.adquirir_bloqueio_feed("g1_economia", 300) is True
    assert repo.adquirir_bloqueio_feed("g1_economia", 300) is False

    agora = datetime(2026, 11, 28, 18, 0, 0, tzinfo=UTC)
    noticia = NoticiaRssColetada(
        identificador_feed="g1_economia",
        guid_item="guid_pg_1",
        titulo="Notícia Postgres",
        link="https://g1.globo.com/economia/pg.ghtml",
        resumo="Resumo",
        categorias=("economia",),
        publicado_em_utc=agora,
        coletado_em_utc=agora,
        hash_deduplicacao="hash_pg_01",
    )
    ins, dup = repo.registrar_sucesso_coleta(
        identificador_feed="g1_economia",
        noticias_novas=(noticia,),
        duplicadas_intra_feed=0,
        novo_etag='"etag-pg"',
        nova_ultima_modificacao=None,
        instante_utc=agora,
    )
    assert ins == 1
    assert dup == 0

    estado = repo.obter_estado_feed("g1_economia")
    assert estado.ultimo_status == StatusExecucaoFeed.SUCESSO
    assert estado.etag == '"etag-pg"'

    repo.registrar_envio_dlq(
        RegistroMensagemDlq(
            identificador_feed="g1_falha",
            fila_origem="enl.rss.ingestion",
            fila_dlq="enl.ops.dlq",
            exchange_dlx="enl.dlx",
            tentativas_executadas=3,
            motivo_erro="HTTP 503",
            registrado_em_utc=agora,
        )
    )
    assert len(repo.listar_registros_dlq()) == 1


def test_aplicacao_celery_lakehouse_e_cli_oficial() -> None:
    app_celery = criar_aplicacao_celery_padrao(
        RAIZ_PROJETO / "config" / "g1_rss.yaml"
    )
    assert app_celery.configuracao.fila_padrao == "enl.rss.ingestion"
    assert app_celery.configuracao.confirmacao_tardia_acks_late is True
    assert len(app_celery.configuracao.agenda_beat) == 3
    assert "enl.rss.coletar_feed_individual" in app_celery.tarefas_registradas

    cod_1, rel_1 = executar_cli(["inspecionar-fundacao"], RAIZ_PROJETO)
    assert cod_1 == 0
    assert rel_1["status"] == "OK"
    assert rel_1["total_volumes_garantidos"] == 14

    cod_2, rel_2 = executar_cli(["simular-escala", "--feeds", "20"], RAIZ_PROJETO)
    assert cod_2 == 0
    assert rel_2["total_feeds_elegiveis"] == 20

    cod_3, rel_3 = executar_cli(["validar-e2e"], RAIZ_PROJETO)
    assert cod_3 == 0
    assert rel_3["aprovado_ponta_a_ponta"] is True
