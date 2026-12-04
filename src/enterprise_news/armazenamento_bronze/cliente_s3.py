"""Cliente de Object Storage S3-compatible com escrita idempotente e validação SHA-256."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol, final, runtime_checkable

from enterprise_news.nucleo_dominio.excecoes_dominio import ErroArmazenamentoObjetos
from enterprise_news.persistencia_operacional.modelos_operacionais import obter_utc_agora


@final
@dataclass(frozen=True)
class ObjetoS3Armazenado:
    """Representação imutável de um objeto gravado no object storage S3."""

    bucket: str
    chave_objeto: str
    conteudo_bytes: bytes
    tipo_conteudo: str
    sha256_hex: str
    metadados: Mapping[str, str]
    gravado_em_utc: datetime = field(default_factory=obter_utc_agora)

    @property
    def checksum_sha256(self) -> str:
        """Alias semântico em português para o hash SHA-256 do objeto."""
        return self.sha256_hex


@runtime_checkable
class ClienteObjectStorageProtocolo(Protocol):
    """Protocolo de cliente S3-compatible (RustFS/MinIO) para a Camada Bronze."""

    def objeto_existe(self, bucket: str, chave_objeto: str) -> bool:
        """Verifica se já existe objeto gravado para `(bucket, chave_objeto)`."""
        ...

    def gravar_objeto_idempotente(
        self,
        bucket: str,
        chave_objeto: str,
        conteudo_bytes: bytes,
        tipo_conteudo: str,
        metadados: dict[str, str],
    ) -> tuple[ObjetoS3Armazenado, bool]:
        """Grava objeto de forma idempotente; retorna `(objeto, novo_gravado)`."""
        ...

    def ler_objeto(self, bucket: str, chave_objeto: str) -> ObjetoS3Armazenado:
        """Recupera o objeto gravado no bucket ou lança ErroArmazenamentoObjetos."""
        ...

    def listar_chaves_prefixo(self, bucket: str, prefixo: str) -> tuple[str, ...]:
        """Lista todas as chaves do bucket que iniciam pelo prefixo informado."""
        ...


@final
class ClienteObjectStorageMemoriaS3:
    """Implementação S3-compatible em memória para testes de idempotência e replay."""

    def __init__(self, validar_checksum_sha256: bool = True) -> None:
        self._validar_checksum = validar_checksum_sha256
        self._buckets: dict[str, dict[str, ObjetoS3Armazenado]] = {}

    def objeto_existe(self, bucket: str, chave_objeto: str) -> bool:
        """Indica se a chave já foi persistida no bucket informado."""
        return chave_objeto in self._buckets.get(bucket, {})

    def gravar_objeto_idempotente(
        self,
        bucket: str,
        chave_objeto: str,
        conteudo_bytes: bytes,
        tipo_conteudo: str,
        metadados: dict[str, str],
    ) -> tuple[ObjetoS3Armazenado, bool]:
        """Persiste objeto se ausente; se já existir com mesmo hash, ignora sem duplicar."""
        if not bucket.strip() or not chave_objeto.strip():
            raise ErroArmazenamentoObjetos("Bucket e chave do objeto S3 não podem ser vazios.")

        sha256_hex = hashlib.sha256(conteudo_bytes).hexdigest()
        tabela_bucket = self._buckets.setdefault(bucket, {})
        existente = tabela_bucket.get(chave_objeto)

        if existente is not None:
            if self._validar_checksum and existente.sha256_hex != sha256_hex:
                raise ErroArmazenamentoObjetos(
                    f"Conflito de integridade SHA-256 em s3://{bucket}/{chave_objeto}: "
                    f"esperado {existente.sha256_hex}, recebido {sha256_hex}."
                )
            return existente, False

        metadados_finais = dict(metadados)
        metadados_finais.setdefault("sha256", sha256_hex)
        novo_objeto = ObjetoS3Armazenado(
            bucket=bucket,
            chave_objeto=chave_objeto,
            conteudo_bytes=conteudo_bytes,
            tipo_conteudo=tipo_conteudo,
            sha256_hex=sha256_hex,
            metadados=metadados_finais,
        )
        tabela_bucket[chave_objeto] = novo_objeto
        return novo_objeto, True

    def ler_objeto(self, bucket: str, chave_objeto: str) -> ObjetoS3Armazenado:
        """Lê objeto armazenado em memória e valida integridade SHA-256."""
        objeto = self._buckets.get(bucket, {}).get(chave_objeto)
        if objeto is None:
            raise ErroArmazenamentoObjetos(
                f"Objeto não encontrado em s3://{bucket}/{chave_objeto}."
            )
        if self._validar_checksum:
            calculado = hashlib.sha256(objeto.conteudo_bytes).hexdigest()
            if calculado != objeto.sha256_hex:
                raise ErroArmazenamentoObjetos(
                    f"Checksum corrompido ao ler s3://{bucket}/{chave_objeto}."
                )
        return objeto

    def listar_chaves_prefixo(self, bucket: str, prefixo: str) -> tuple[str, ...]:
        """Retorna chaves ordenadas que iniciam com `prefixo` dentro do `bucket`."""
        tabela_bucket = self._buckets.get(bucket, {})
        return tuple(
            sorted(chave for chave in tabela_bucket if chave.startswith(prefixo))
        )


@runtime_checkable
class ProtocoloCorpoStreamingS3(Protocol):
    """Protocolo mínimo do corpo retornado por `get_object` no boto3."""

    def read(self) -> bytes:
        """Lê todos os bytes do corpo retornado pelo S3."""
        ...


@runtime_checkable
class ProtocoloClienteBaixoNivelBoto3(Protocol):
    """Protocolo fortemente tipado para operações S3 de baixo nível do boto3."""

    def head_bucket(self, *, Bucket: str) -> Mapping[str, object]:
        """Verifica existência do bucket no object storage."""
        ...

    def create_bucket(self, *, Bucket: str) -> Mapping[str, object]:
        """Cria um novo bucket no object storage."""
        ...

    def head_object(self, *, Bucket: str, Key: str) -> Mapping[str, object]:
        """Verifica existência de objeto no bucket."""
        ...

    def put_object(
        self,
        *,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str,
        Metadata: Mapping[str, str],
    ) -> Mapping[str, object]:
        """Grava objeto binário com metadados no bucket."""
        ...

    def get_object(self, *, Bucket: str, Key: str) -> Mapping[str, object]:
        """Recupera objeto e metadados do bucket."""
        ...

    def list_objects_v2(self, *, Bucket: str, Prefix: str) -> Mapping[str, object]:
        """Lista objetos do bucket filtrados por prefixo."""
        ...


@final
class ClienteObjectStorageBoto3S3:
    """Adaptador S3-compatible (RustFS/MinIO) sobre cliente boto3 com escrita idempotente."""

    def __init__(
        self,
        endpoint_url: str,
        cliente_boto3: ProtocoloClienteBaixoNivelBoto3,
        validar_checksum_sha256: bool = True,
    ) -> None:
        self._endpoint_url = endpoint_url
        self._cliente = cliente_boto3
        self._validar_checksum = validar_checksum_sha256

    @property
    def endpoint_url(self) -> str:
        """Endpoint HTTP S3 configurado para o cliente."""
        return self._endpoint_url

    def garantir_bucket(self, bucket: str) -> bool:
        """Garante que o bucket exista; retorna True se criado agora, False se já existia."""
        try:
            self._cliente.head_bucket(Bucket=bucket)
            return False
        except Exception:
            self._cliente.create_bucket(Bucket=bucket)
            return True

    def objeto_existe(self, bucket: str, chave_objeto: str) -> bool:
        """Verifica via HEAD se o objeto já existe no bucket S3."""
        try:
            self._cliente.head_object(Bucket=bucket, Key=chave_objeto)
            return True
        except Exception:
            return False

    def gravar_objeto_idempotente(
        self,
        bucket: str,
        chave_objeto: str,
        conteudo_bytes: bytes,
        tipo_conteudo: str,
        metadados: dict[str, str],
    ) -> tuple[ObjetoS3Armazenado, bool]:
        """Executa PUT idempotente validando SHA-256 quando o objeto já existe."""
        sha256_hex = hashlib.sha256(conteudo_bytes).hexdigest()
        if self.objeto_existe(bucket, chave_objeto):
            existente = self.ler_objeto(bucket, chave_objeto)
            if self._validar_checksum and existente.sha256_hex != sha256_hex:
                raise ErroArmazenamentoObjetos(
                    f"Conflito SHA-256 em s3://{bucket}/{chave_objeto}."
                )
            return existente, False

        metadados_envio = dict(metadados)
        metadados_envio.setdefault("sha256", sha256_hex)
        self._cliente.put_object(
            Bucket=bucket,
            Key=chave_objeto,
            Body=conteudo_bytes,
            ContentType=tipo_conteudo,
            Metadata=metadados_envio,
        )
        return (
            ObjetoS3Armazenado(
                bucket=bucket,
                chave_objeto=chave_objeto,
                conteudo_bytes=conteudo_bytes,
                tipo_conteudo=tipo_conteudo,
                sha256_hex=sha256_hex,
                metadados=metadados_envio,
            ),
            True,
        )

    def ler_objeto(self, bucket: str, chave_objeto: str) -> ObjetoS3Armazenado:
        """Recupera um objeto do bucket S3 via `get_object`."""
        try:
            resposta = self._cliente.get_object(Bucket=bucket, Key=chave_objeto)
        except Exception as erro:
            raise ErroArmazenamentoObjetos(
                f"Falha ao ler s3://{bucket}/{chave_objeto}: {erro}"
            ) from erro

        corpo = resposta.get("Body")
        if not isinstance(corpo, ProtocoloCorpoStreamingS3):
            raise ErroArmazenamentoObjetos(
                f"Corpo S3 inválido retornado para s3://{bucket}/{chave_objeto}."
            )
        dados = corpo.read()
        sha256_hex = hashlib.sha256(dados).hexdigest()
        tipo_bruto = resposta.get("ContentType")
        tipo_conteudo = str(tipo_bruto) if tipo_bruto is not None else "application/octet-stream"
        meta_bruta = resposta.get("Metadata")
        metadados: dict[str, str] = {}
        if isinstance(meta_bruta, Mapping):
            metadados = {str(k): str(v) for k, v in meta_bruta.items()}

        return ObjetoS3Armazenado(
            bucket=bucket,
            chave_objeto=chave_objeto,
            conteudo_bytes=dados,
            tipo_conteudo=tipo_conteudo,
            sha256_hex=sha256_hex,
            metadados=metadados,
        )

    def listar_chaves_prefixo(self, bucket: str, prefixo: str) -> tuple[str, ...]:
        """Lista chaves ordenadas sob o prefixo informado via `list_objects_v2`."""
        resposta = self._cliente.list_objects_v2(Bucket=bucket, Prefix=prefixo)
        conteudos = resposta.get("Contents")
        if not isinstance(conteudos, list):
            return ()
        chaves: list[str] = []
        for item in conteudos:
            if isinstance(item, Mapping) and "Key" in item:
                chaves.append(str(item["Key"]))
        return tuple(sorted(chaves))
