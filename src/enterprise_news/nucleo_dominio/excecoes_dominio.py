"""Exceções de domínio do Enterprise News Lakehouse."""


class ErroEnterpriseNews(Exception):
    """Exceção base para erros de domínio do Enterprise News Lakehouse."""


class ErroArquivoConfiguracao(ErroEnterpriseNews):
    """Erro lançado quando um arquivo de configuração não existe ou não pode ser lido."""


class ErroValidacaoConfiguracao(ErroEnterpriseNews):
    """Erro lançado quando o conteúdo de configuração viola regras de domínio."""


class ErroInspecaoInfraestrutura(ErroEnterpriseNews):
    """Erro lançado quando a inspeção do Docker Compose ou volumes detecta violação."""


class ErroTransporteHttpRss(ErroEnterpriseNews):
    """Erro lançado em falhas de rede, timeout ou resposta HTTP inválida na coleta RSS."""

    def __init__(
        self,
        mensagem: str,
        *,
        codigo_http: int | None = None,
        tentar_novamente_apos_segundos: float | None = None,
    ) -> None:
        super().__init__(mensagem)
        self._codigo_http = codigo_http
        self._tentar_novamente_apos_segundos = tentar_novamente_apos_segundos

    @property
    def codigo_http(self) -> int | None:
        """Código HTTP associado ao erro, quando disponível."""
        return self._codigo_http

    @property
    def tentar_novamente_apos_segundos(self) -> float | None:
        """Atraso sugerido pelo cabeçalho Retry-After em segundos, quando presente."""
        return self._tentar_novamente_apos_segundos


class ErroAnaliseXmlRss(ErroEnterpriseNews):
    """Erro lançado quando o XML do feed RSS é vazio, malformado ou incompatível."""


class ErroLimiteTaxaDominio(ErroEnterpriseNews):
    """Erro lançado quando o limite de requisições por minuto de um domínio é atingido."""


class ErroConcorrenciaFeed(ErroEnterpriseNews):
    """Erro lançado quando um feed já possui execução concorrente com lock ativo."""


class ErroPersistenciaOperacional(ErroEnterpriseNews):
    """Erro lançado em falhas de leitura ou gravação no repositório operacional."""


class ErroArmazenamentoObjetos(ErroEnterpriseNews):
    """Erro lançado em falhas de escrita, leitura ou integridade no object storage S3."""


class ErroTransicaoCheckpoint(ErroEnterpriseNews):
    """Erro lançado ao tentar uma transição de estado inválida de checkpoint Bronze."""


class ErroDerivaSchema(ErroEnterpriseNews):
    """Erro lançado quando o registro Bronze apresenta deriva de schema incompatível."""


class ErroQualidadeDados(ErroEnterpriseNews):
    """Erro lançado quando um lote falha nas expectativas mínimas de qualidade de dados."""


class ErroCatalogoTrino(ErroEnterpriseNews):
    """Erro lançado quando um catálogo Trino obrigatório está ausente ou mal configurado."""


class ErroContratoDbt(ErroEnterpriseNews):
    """Erro lançado quando um modelo ou teste de contrato dbt (schema.yml) falha."""


class ErroConformidadeLgpd(ErroEnterpriseNews):
    """Erro lançado quando há violação de minimização ou política LGPD."""


class ErroDashboardSuperset(ErroEnterpriseNews):
    """Erro lançado quando um dashboard Superset viola contrato ou expõe dados sensíveis."""
