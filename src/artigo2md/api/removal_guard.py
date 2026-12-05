"""Serviço da trava contra remoção em massa (feature `document-index`, FASE 10; FR-027 a FR-032, SC-006).

Junta a regra pura de `indexing/guard.py` com o banco: lê o que o índice tem agora e o que já foi removido na
janela, decide se a remoção exige confirmação, emite e consome a confirmação de uso único e registra recusa e
remoção no histórico. Tudo roda DENTRO da transação do chamador (a mesma que apaga), de modo que "consumir o token" e
"remover" valem juntos ou nenhum dos dois.

## Regras que valem aqui

- Base da soma da janela: `window_base="window_start"` (documentos indexados agora MAIS os removidos na janela de 24 h;
  decisão do operador em 2026-12-05, block-012, opção B, dec-058).
- A trava protege contra ACIDENTE, não contra um cliente local malicioso que repete o pedido com os cabeçalhos
  devolvidos no próprio 409 (dec-036; contracts/http-index.md "Limite honesto da trava"). Nada além do especificado.
- Token: 32 bytes de `secrets`, devolvido UMA vez no corpo da recusa; o banco guarda só o SHA-256; a comparação com o
  hash guardado é em tempo constante (`guard.token_matches`). O valor do token nunca vai a log, histórico, auditoria
  nem mensagem de erro (FR-040): este módulo não loga nada.
- Uso único: o consumo é um `UPDATE ... WHERE used_at IS NULL` atômico, na transação da remoção. Qualquer tentativa
  que falha (token desconhecido, usado, vencido, de outra operação, com contagem diferente) NÃO remove nada e emite
  uma confirmação NOVA para a (projeto, operação), o que invalida a anterior ainda não usada: a confirmação que
  falhou nunca mais vale.
- A recusa grava (token novo e evento `index_removal_refused`) e por isso a transação do chamador precisa COMMITAR
  antes de a rota levantar o erro devolvido: `authorize_removal` devolve o erro, não o levanta.

Não importa `artigo2md.embedding.*`, `torch` nem bibliotecas de modelo (isolamento da API, FR-029).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..indexing import guard
from .errors import INDEX_REMOVAL_REQUIRED_TEMPLATE, ApiError
from .security import REMOVAL_CHUNKS_HEADER, REMOVAL_DOCUMENTS_HEADER, REMOVAL_TOKEN_HEADER

ORIGIN_API = "api"
MAX_COUNT_DIGITS = 10  # contagens do banco cabem em integer (2**31 - 1 tem 10 dígitos)
MAX_TOKEN_CHARS = 256


@dataclass(frozen=True)
class PresentedConfirmation:
    """O que o cliente apresentou. `token is None` = nenhuma confirmação (pedido inicial). Contagem ausente ou mal
    formada vira `None` e a confirmação é recusada como inválida. `repr` nunca mostra o token."""

    token: str | None = None
    documents: int | None = None
    chunks: int | None = None

    def __repr__(self) -> str:
        return f"PresentedConfirmation(has_token={self.token is not None})"


def _digits(raw: str | None) -> int | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text.isascii() or not text.isdigit() or len(text) > MAX_COUNT_DIGITS:
        return None
    return int(text)


def read_presented(headers: Mapping[str, str]) -> PresentedConfirmation:
    """Lê os três cabeçalhos da confirmação. Cabeçalho de token vazio ou longo demais conta como token apresentado e
    inválido (não como pedido inicial), para o cliente receber a confirmação nova."""
    raw = headers.get(REMOVAL_TOKEN_HEADER)
    if raw is None:
        return PresentedConfirmation()
    token = raw.strip()
    if not token or len(token) > MAX_TOKEN_CHARS:
        token = "?"  # nunca confere (o hash de um texto de 1 caractere não é o de um token emitido)
    return PresentedConfirmation(
        token=token, documents=_digits(headers.get(REMOVAL_DOCUMENTS_HEADER)),
        chunks=_digits(headers.get(REMOVAL_CHUNKS_HEADER)),
    )


def confirmation_body(confirmation: Any, token: str, documents: int, chunks: int) -> dict[str, Any]:
    """Objeto `confirmation` da resposta (contracts/http-index.md §DELETE index). O único lugar onde o token sai."""
    return {
        "token": token, "operation": confirmation.operation, "documents": documents, "chunks": chunks,
        "expires_at": confirmation.expires_at.isoformat(),
    }


async def _refuse(
    tx: Any, project_id: int, operation: str, documents: int, chunks: int, code: str
) -> ApiError:
    """Emite a confirmação nova (apaga a anterior ainda viva da mesma (projeto, operação)) e registra a recusa."""
    issued = guard.issue_token()
    confirmation = await tx.issue_index_removal_confirmation(
        project_id, operation, issued.sha256, documents, chunks, guard.DEFAULT_CONFIRMATION_TTL
    )
    await tx.record_index_removal_refusal(project_id, operation, documents, chunks)
    message = INDEX_REMOVAL_REQUIRED_TEMPLATE.format(documents=documents, chunks=chunks) \
        if code == "index_removal_confirmation_required" else None
    return ApiError(code, message, extra={
        "confirmation": confirmation_body(confirmation, issued.reveal(), documents, chunks)
    })


async def _confirmation_verdict(
    tx: Any, project_id: int, operation: str, documents: int, chunks: int, presented: PresentedConfirmation
) -> str:
    if presented.documents != documents or presented.chunks != chunks:
        return guard.CONFIRMATION_COUNT
    live = await tx.get_live_index_removal_confirmation(project_id, operation)
    if live is None:
        return guard.CONFIRMATION_INVALID
    stored, db_now = live
    record = guard.ConfirmationRecord(
        stored.token_sha256, stored.operation, stored.documents_count, stored.chunks_count, stored.expires_at
    )
    verdict = guard.check_confirmation(
        record, presented.token, operation=operation, documents_count=documents, chunks_count=chunks, now=db_now
    )
    if verdict != guard.CONFIRMATION_OK:
        return verdict
    if not await tx.consume_index_removal_confirmation(project_id, operation, stored.token_sha256, documents, chunks):
        return guard.CONFIRMATION_USED  # perdeu a corrida: outro pedido consumiu entre a leitura e o UPDATE
    return guard.CONFIRMATION_OK


async def authorize_removal(
    tx: Any,
    project_id: int,
    operation: str,
    *,
    indexed_documents: int,
    removing_documents: int,
    removing_chunks: int,
    presented: PresentedConfirmation,
) -> ApiError | None:
    """`None` = a remoção pode seguir (sem trava ou confirmação válida, já consumida nesta transação);
    `ApiError` = recusada, com a confirmação nova gravada: o chamador SAI da transação normalmente (commit) e só
    então levanta o erro. A transação precisa ter travado o projeto antes (`lock_index_removal_scope`)."""
    window_removed = await tx.sum_index_removals_in_window(project_id, guard.DEFAULT_WINDOW)
    decision = guard.evaluate_removal(
        operation=operation, indexed_documents=indexed_documents, removing_documents=removing_documents,
        window_removed_documents=window_removed, window_base=guard.WINDOW_BASE_START,
    )
    if not decision.requires_confirmation:
        return None
    if presented.token is None:
        return await _refuse(
            tx, project_id, operation, removing_documents, removing_chunks, "index_removal_confirmation_required"
        )
    verdict = await _confirmation_verdict(
        tx, project_id, operation, removing_documents, removing_chunks, presented
    )
    if verdict == guard.CONFIRMATION_OK:
        return None
    return await _refuse(
        tx, project_id, operation, removing_documents, removing_chunks, "index_removal_confirmation_invalid"
    )


@dataclass(frozen=True)
class AbsentRemoval:
    """Desfecho de `remove_absent_documents`: `refusal` (a trava recusou; o chamador sai da transação e levanta) ou o
    que foi removido do índice (`documents`, `chunks`)."""

    refusal: ApiError | None = None
    documents: int = 0
    chunks: int = 0


async def remove_absent_documents(tx: Any, project_id: int, presented: PresentedConfirmation) -> AbsentRemoval:
    """Remoção definitiva do índice dos documentos `absent` (FR-031, tarefa 10.6.2), SEMPRE pela trava com a operação
    `delete_documents` (soma da janela e base B: `authorize_removal`). Roda na transação do chamador, que a COMMITA em
    qualquer desfecho (a recusa grava a confirmação nova). Nenhuma rota atual a chama: a operação que a usa chega com
    a feature que remover documentos (10.6.3). Sem documento ausente com trechos, não faz nada."""
    scope = await tx.lock_index_removal_scope(project_id)
    absent = await tx.list_absent_indexed_documents(project_id)
    if not absent:
        return AbsentRemoval()
    documents, chunks = len(absent), sum(count for _, count in absent)
    refusal = await authorize_removal(
        tx, project_id, "delete_documents", indexed_documents=scope.documents, removing_documents=documents,
        removing_chunks=chunks, presented=presented,
    )
    if refusal is not None:
        return AbsentRemoval(refusal=refusal)
    await tx.delete_documents_index(project_id, [document_id for document_id, _ in absent])
    await tx.record_index_removal(project_id, "delete_documents", documents, chunks, ORIGIN_API)
    return AbsentRemoval(documents=documents, chunks=chunks)
