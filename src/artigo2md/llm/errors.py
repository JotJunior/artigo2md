"""Erros tipificados da camada de LLM (data-model, entidade LLMError; FR-009, FR-012)."""

from __future__ import annotations

# Mensagens em português por código. A mensagem nunca carrega a chave nem texto bruto do provedor sem máscara.
MESSAGES: dict[str, str] = {
    "key_rejected": "A chave da Anthropic foi recusada pelo provedor. Confira a chave nas configurações.",
    "notice_not_accepted": "O aviso sobre o envio de trechos ao provedor externo ainda não foi aceito.",
    "key_missing": "Não há chave da Anthropic disponível para a API. Cadastre a chave no aplicativo.",
    "no_connection": "Não foi possível conectar ao provedor. Verifique a conexão com a internet.",
    "rate_limited": "O limite de requisições do provedor foi atingido. Tente de novo em instantes.",
    "insufficient_credit": "A conta da Anthropic está sem saldo. Adicione créditos à conta e tente de novo.",
    "permission_denied": "A chave da Anthropic não tem permissão para este pedido. Confira a chave e a conta.",
    "provider_overloaded": "O serviço da Anthropic está sobrecarregado no momento. Tente de novo em instantes.",
    "context_exceeded": "O histórico enviado excede o que o modelo aceita.",
    "interrupted": "A geração foi interrompida antes de terminar.",
    "local_unavailable": "O provedor local (Ollama) não está disponível. Verifique se ele está instalado e em execução.",
    "tools_not_supported": "O modelo escolhido não suporta o uso de ferramentas.",
    "invalid_tool_call": "O modelo devolveu uma chamada de ferramenta inválida.",
    "timeout": "O provedor demorou demais para responder.",
    "provider_error": "O provedor devolveu um erro.",
    "non_text_content": "Só conteúdo textual é aceito pelo assistente.",
    "request_too_large": "O pedido excede o tamanho máximo permitido.",
}

CODES: tuple[str, ...] = tuple(MESSAGES)


class LLMError(Exception):
    """Erro tipificado da camada de LLM.

    `detail` guarda texto livre já mascarado (mensagem do provedor). `raw_for_diagnostics` guarda texto bruto
    (por exemplo, o JSON inválido de uma chamada de ferramenta) e NÃO aparece em `str()`, `repr()` nem no log
    padrão (FR-012): quem precisa dele lê o atributo de forma explícita.
    """

    def __init__(
        self,
        code: str,
        *,
        detail: str | None = None,
        retry_after_s: int | None = None,
        raw_for_diagnostics: str | None = None,
    ) -> None:
        if code not in MESSAGES:
            raise ValueError(f"código de erro desconhecido: {code!r}")
        self.code = code
        self.message = MESSAGES[code]
        self.detail = detail
        self.retry_after_s = retry_after_s if code == "rate_limited" else None
        self.raw_for_diagnostics = raw_for_diagnostics
        super().__init__(self.message)

    def __str__(self) -> str:
        if self.detail:
            return f"{self.message} ({self.detail})"
        return self.message

    def __repr__(self) -> str:
        return f"LLMError(code={self.code!r})"

    def __reduce__(self):  # o texto bruto não atravessa serialização
        return (_rebuild, (self.code, self.detail, self.retry_after_s))


def _rebuild(code: str, detail: str | None, retry_after_s: int | None) -> LLMError:
    return LLMError(code, detail=detail, retry_after_s=retry_after_s)
