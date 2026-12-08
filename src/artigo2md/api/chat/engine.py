"""`ChatEngine`: geração em tarefa própria, cancelamento e geração órfã (chat-engine, tarefa 5.6; FR-006, FR-007, SC-006;
research Decisions 2, 15 e 19; quickstart, cenário 9).

Cada pergunta aceita vira UMA tarefa `asyncio` que conduz o ciclo (`cycle.GenerationCycle`) e escreve os eventos numa
fila limitada; a resposta SSE só lê essa fila (`AnswerStream`). A tarefa termina e grava o estado final MESMO quando o
cliente some: gravar dentro do gerador da resposta HTTP seria frágil, porque o Starlette o cancela na desconexão.
Desconexão do cliente (`AnswerStream.close`) ou `cancel` pedem o cancelamento da `Generation` do provedor e a mensagem
parcial fica `interrupted` (FR-006); depois da desconexão os eventos são descartados, então uma fila cheia nunca trava a
tarefa.

Registro em memória `conversation_id -> geração ativa` recusa a segunda pergunta (FR-007; o índice único parcial do
banco é a segunda barreira). Respostas `generating` que não estão no registro (a API caiu no meio) passam a
`interrupted` com `api_restarted` na primeira operação depois da partida e antes de aceitar cada pergunta (Decision 15).
O texto parcial que só existia em memória se perde. Premissa herdada da API: um único processo.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from ...store.errors import GenerationActiveError
from ...store.models import Conversation
from .cycle import CycleEvent, CycleSettings, FinalEvent, GenerationCycle

logger = logging.getLogger("artigo2md.api")

DEFAULT_QUEUE_SIZE = 256  # eventos pendentes por resposta; o cliente lento segura a tarefa, o ausente não
HISTORY_PAGE = 500  # igual a `MAX_CHAT_PAGE` do store
MESSAGE_ALREADY_GENERATING = "Já há uma resposta sendo gerada nesta conversa."
_END = object()


@dataclass
class AnswerStream:
    """Lado do cliente de uma resposta em geração. `events()` entrega os eventos até o `FinalEvent`; `close()` é a
    desconexão: cancela a geração e descarta o que ainda viria (idempotente, síncrono, seguro em `finally`)."""

    conversation_id: int
    user_message_id: int
    message_id: int
    provider: str
    model: str
    _queue: asyncio.Queue = field(repr=False)
    _detached: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    _engine: ChatEngine | None = field(default=None, repr=False)

    @property
    def detached(self) -> bool:
        return self._detached.is_set()

    async def events(self) -> AsyncIterator[CycleEvent]:
        try:
            while True:
                item = await self._queue.get()
                if item is _END:
                    return
                yield item
        finally:
            self.close()

    def close(self) -> None:
        if self._detached.is_set():
            return
        self._detached.set()
        if self._engine is not None:
            self._engine._cancel_nowait(self.conversation_id, self.message_id)


@dataclass
class _Active:
    conversation_id: int
    message_id: int
    cycle: GenerationCycle
    task: asyncio.Task | None = None
    cancel_task: asyncio.Task | None = None
    on_finish: Callable[[], Awaitable[None]] | None = None


class ChatEngine:
    def __init__(self, services: Any, *, settings: CycleSettings | None = None, queue_size: int = DEFAULT_QUEUE_SIZE):
        self._services = services
        self._settings = settings or CycleSettings()
        self._queue_size = queue_size
        self._active: dict[int, _Active] = {}
        self._accept = asyncio.Lock()
        self._recovered = False

    # -- consulta -------------------------------------------------------------------------------------------

    def is_active(self, conversation_id: int) -> bool:
        return conversation_id in self._active

    def active_message_ids(self) -> list[int]:
        return sorted(item.message_id for item in self._active.values())

    # -- geração órfã (Decision 15) --------------------------------------------------------------------------

    async def recover_stale(self) -> int:
        """Respostas `generating` fora do registro viram `interrupted` (`api_restarted`). Devolve quantas."""
        store = await self._services.get_store()
        interrupted = await store.interrupt_stale_generations(self.active_message_ids())
        self._recovered = True
        if interrupted:
            logger.warning("%d geração(ões) de resposta ficaram órfãs e foram interrompidas.", len(interrupted))
        return len(interrupted)

    async def ensure_recovered(self) -> None:
        """Primeira operação de conversa depois da partida: recupera as órfãs uma vez (idempotente)."""
        if self._recovered:
            return
        async with self._accept:
            if not self._recovered:
                await self.recover_stale()

    # -- pergunta -------------------------------------------------------------------------------------------

    async def ask(
        self,
        conversation: Conversation,
        content: str,
        *,
        provider: Any,
        model: str,
        on_finish: Callable[[], Awaitable[None]] | None = None,
    ) -> AnswerStream:
        """Aceita a pergunta: grava `role = user`, abre a resposta `generating` e inicia a tarefa. Conversa com geração
        ativa → `GenerationActiveError` (409 `conversation_busy` na rota); nada é gravado nesse caso.

        `on_finish` (opcional) roda uma vez quando a tarefa termina, depois de gravado o estado final: é onde a rota
        fecha o provedor que ela abriu para esta pergunta. Falha nele é registrada e nunca propaga."""
        store = await self._services.get_store()
        async with self._accept:  # decisão e registro atômicos: nenhuma recuperação mata a resposta que nasce
            if conversation.id in self._active:
                raise GenerationActiveError(MESSAGE_ALREADY_GENERATING)
            await self.recover_stale()
            history = await self._all_messages(store, conversation.id)
            if any(message.status == "generating" for message in history):  # outro processo: segunda barreira
                raise GenerationActiveError(MESSAGE_ALREADY_GENERATING)
            user = await store.add_user_message(conversation.id, content)
            started = await store.start_assistant_message(conversation.id, provider.provider_id.value, model)
            cycle = GenerationCycle(
                self._services, conversation, started.id, content, history, provider, model, settings=self._settings
            )
            queue: asyncio.Queue = asyncio.Queue(maxsize=self._queue_size)
            stream = AnswerStream(
                conversation.id, user.id, started.id, provider.provider_id.value, model, queue, _engine=self
            )
            active = _Active(conversation.id, started.id, cycle, on_finish=on_finish)
            self._active[conversation.id] = active
            active.task = asyncio.create_task(self._drive(active, stream, queue))
        return stream

    @staticmethod
    async def _all_messages(store: Any, conversation_id: int) -> list[Any]:
        messages: list[Any] = []
        while True:
            page = await store.list_messages(conversation_id, HISTORY_PAGE, len(messages))
            messages.extend(page)
            if len(page) < HISTORY_PAGE:
                return messages

    async def _drive(self, active: _Active, stream: AnswerStream, queue: asyncio.Queue) -> None:
        async def emit(event: CycleEvent) -> None:
            if stream.detached:
                return
            try:
                queue.put_nowait(event)
                return
            except asyncio.QueueFull:
                pass
            put = asyncio.ensure_future(queue.put(event))
            gone = asyncio.ensure_future(stream._detached.wait())
            try:
                await asyncio.wait({put, gone}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for pending in (put, gone):
                    if not pending.done():
                        pending.cancel()

        try:
            await active.cycle.run(emit)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — a mensagem continua `generating` até a próxima recuperação
            logger.error("A resposta %d terminou sem gravar o estado final (%s).", active.message_id, type(exc).__name__)
        finally:
            self._active.pop(active.conversation_id, None)
            try:
                queue.put_nowait(_END)
            except asyncio.QueueFull:
                pass  # o cliente (se ainda existe) está parado na fila cheia: o `close()` dele encerra o resto
            if active.on_finish is not None:
                try:
                    await active.on_finish()
                except Exception as exc:  # noqa: BLE001 — limpeza nunca derruba a tarefa
                    logger.warning("A limpeza da resposta %d falhou (%s).", active.message_id, type(exc).__name__)

    # -- cancelamento ---------------------------------------------------------------------------------------

    async def cancel(self, conversation_id: int) -> int | None:
        """Cancela a geração ativa da conversa (idempotente). Devolve o `id` da mensagem cancelada, ou `None` se
        não havia geração. O estado final (`interrupted`) é gravado pela tarefa; use `wait` para aguardá-lo."""
        active = self._active.get(conversation_id)
        if active is None:
            return None
        await active.cycle.cancel()
        return active.message_id

    def _cancel_nowait(self, conversation_id: int, message_id: int) -> None:
        active = self._active.get(conversation_id)
        if active is None or active.message_id != message_id or active.cancel_task is not None:
            return
        active.cancel_task = asyncio.ensure_future(active.cycle.cancel())

    async def wait(self, conversation_id: int, timeout: float | None = None) -> None:
        """Aguarda o fim da geração ativa (se houver), já com o estado final gravado."""
        active = self._active.get(conversation_id)
        if active is not None and active.task is not None:
            await asyncio.wait_for(asyncio.shield(active.task), timeout)

    async def shutdown(self, timeout: float = 5.0) -> None:
        """Encerra a API: cancela as gerações ativas e espera cada tarefa gravar `interrupted`."""
        for active in list(self._active.values()):
            await active.cycle.cancel()
        tasks = [a.task for a in list(self._active.values()) if a.task is not None]
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)
            for task in tasks:
                if not task.done():
                    task.cancel()


__all__ = ["AnswerStream", "ChatEngine", "FinalEvent"]
