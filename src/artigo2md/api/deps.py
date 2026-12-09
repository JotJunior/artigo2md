"""Acesso ao `Store` e ao broker, com 503 em português quando indisponíveis (FR-032).

`Services` vive em `app.state.services`, criado por `create_app`. O `Store` é aberto SOB DEMANDA, na primeira rota
que precisa dele, e a abertura que falha NÃO é guardada: a próxima requisição tenta de novo, então a API volta a
operar sozinha quando o banco retorna, sem reinício (FR-032, SC-006). O broker é fornecido por quem o inicia (a
publicadora de `api/broker.py`, fase 7) via `Services.broker`; enquanto não houver publicadora conectada, as rotas que
publicam respondem `503 broker_unavailable`.

Nada aqui importa `asyncpg`: o `Store` real só é carregado dentro de `Services.get_store`.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from fastapi import APIRouter, Depends, Request

from .errors import ApiError
from .live import LiveHub
from .settings import ApiSettings

logger = logging.getLogger("artigo2md.api")


class Publisher(Protocol):
    """O que as rotas esperam da publicadora AMQP (implementada em `api/broker.py`)."""

    async def publish(self, message: dict[str, Any]) -> None: ...


StoreFactory = Callable[[ApiSettings], Awaitable[Any]]
LocalProbe = Callable[[], Awaitable[Any]]


class StoreNoticeReader:
    """`NoticeReader` do assistente sobre o repositório: versões do aviso já aceitas. Erro de leitura propaga; quem
    lê (`llm.notice.is_notice_accepted`) o trata como "não aceito" (FR-006). Não importa `artigo2md.llm`."""

    def __init__(self, services: "Services") -> None:
        self._services = services

    async def accepted_versions(self) -> list[int]:
        store = await self._services.get_store()
        return [item.notice_version for item in await store.list_notice_acceptances()]


async def _open_real_store(settings: ApiSettings) -> Any:
    from ..store import Store  # carregado aqui para a API subir e responder /health sem o driver
    from ..store.migrator import apply_migrations

    if settings.db is None:
        raise ApiError("database_unavailable")
    # Migra ANTES de abrir o pool (7.6.1). Falha (banco fora ou migração recusada) levanta `StoreError`, que vira
    # `503 database_unavailable`; nada fica guardado, então a próxima requisição tenta de novo (recuperação sozinha).
    await apply_migrations(settings.db)
    return await Store.open(settings.db)


class Services:
    """Dependências externas da API: banco (sob demanda) e broker (fornecido)."""

    def __init__(
        self,
        settings: ApiSettings,
        *,
        store: Any | None = None,
        broker: Publisher | None = None,
        store_factory: StoreFactory | None = None,
        consumer: Any | None = None,
        llm_probe: LocalProbe | None = None,
        llm_client: Any | None = None,
        index_broker: Publisher | None = None,
        rpc_client: Any | None = None,
    ) -> None:
        self.settings = settings
        self.broker = broker
        self.index_broker = index_broker  # publicadora de `index_batch` (`api/index_broker.py`); `None` = fila fora
        self.rpc_client = rpc_client  # cliente RPC da busca (`api/rpc.py`); `None` = busca por sentido indisponível
        self._search_semaphore: asyncio.Semaphore | None = None
        self.inflight: set[int] = set()  # jobs que uma requisição desta API está publicando agora (não republicar)
        self.export_active = False  # uma exportação em zip por vez (S-04)
        self.live = LiveHub()  # fluxo ao vivo por projeto (SSE, `api/live.py`)
        self.consumer = consumer  # `EventConsumer` (fase 7.6); só o estado em memória é lido, por `GET /v1/status`
        # Assistente (llm-providers): tudo sob demanda; `artigo2md.llm` só é importado quando uma rota do assistente o usa.
        self._vault: Any | None = None
        self._llm_probe = llm_probe
        self._llm_client = llm_client
        self.notice_reader = StoreNoticeReader(self)
        self._store = store
        self._injected = store is not None
        self._factory = store_factory or _open_real_store
        self._lock = asyncio.Lock()
        self._embedding_model: Any | None = None  # modelo vigente já registrado em `embedding_models`
        self._embedding_model_lock = asyncio.Lock()
        self._chat: Any | None = None
        self._gateway: Any | None = None
        self._gateway_lock = asyncio.Lock()

    @property
    def search_semaphore(self) -> asyncio.Semaphore:
        """Semáforo de buscas simultâneas (`ARTIGO2MD_SEARCH_MAX_CONCURRENT`), criado na primeira busca."""
        if self._search_semaphore is None:
            self._search_semaphore = asyncio.Semaphore(max(1, self.settings.index.search_max_concurrent))
        return self._search_semaphore

    async def get_embedding_model(self) -> Any:
        """Modelo de embeddings vigente, registrado em `embedding_models` na primeira vez que a API o vê (idempotente
        por nome + commit). Só o sucesso é guardado: com o banco fora, a próxima chamada tenta de novo."""
        config = self.settings.index
        cached = self._embedding_model
        if cached is not None and (cached.name, cached.revision) == (config.embedding_model, config.embedding_revision):
            return cached
        async with self._embedding_model_lock:
            store = await self.get_store()
            self._embedding_model = await store.register_embedding_model(
                config.embedding_model, config.embedding_revision
            )
            return self._embedding_model

    async def get_store(self) -> Any:
        """O `Store` aberto. Falha de abertura vira `ApiError`/`StoreError` (503 `database_unavailable`) e é refeita
        na próxima chamada."""
        if self._store is not None:
            return self._store
        async with self._lock:
            if self._store is None:
                self._store = await self._factory(self.settings)
            return self._store

    # -- Assistente --

    @property
    def chat(self) -> Any:
        """`ChatEngine` das conversas (chat-engine): criado na primeira necessidade, com importação tardia — o módulo
        puxa `artigo2md.llm`, que só as rotas do assistente devem carregar."""
        if self._chat is None:
            from .chat.cycle import CycleSettings
            from .chat.engine import ChatEngine

            config, assistant = self.settings.chat, self.settings.assistant
            self._chat = ChatEngine(self, settings=CycleSettings(
                max_tool_rounds=config.max_tool_rounds, max_tool_result_chars=config.max_tool_result_chars,
                max_request_chars=assistant.max_request_chars, max_tokens=assistant.default_max_tokens,
            ))
        return self._chat

    async def get_gateway(self) -> Any:
        """`GatewayService` do plano de controle do gateway (chat-gateway, tarefa 3.5.1): criado na primeira necessidade
        sobre o `Store` aberto e guardado, porque o limite de requisições, o lock por token e o registro de gerações
        vivem na memória DELE (um por processo da API). Falha de abertura do banco propaga e nada é guardado.
        Importação tardia: só as rotas `gateway-engine` e `gateway` carregam o pacote."""
        if self._gateway is not None:
            return self._gateway
        async with self._gateway_lock:
            if self._gateway is None:
                from .gateway.service import build_gateway_service

                self._gateway = build_gateway_service(await self.get_store(), self.settings.gateway)
            return self._gateway

    @property
    def vault(self) -> Any:
        """Cofre da chave do provedor remoto: só memória desta API, criado na primeira necessidade (FR-028)."""
        if self._vault is None:
            from ..llm.credentials import CredentialVault

            self._vault = CredentialVault()
        return self._vault

    def llm_limits(self) -> Any:
        """Tempos-limite e tetos da camada de LLM a partir da configuração da API."""
        from ..llm._base import Limits, configure_debug_logging

        config = self.settings.assistant
        configure_debug_logging(config.debug)
        return Limits(
            connect_timeout_s=config.connect_timeout_s,
            read_timeout_s=config.read_timeout_s,
            max_request_chars=config.max_request_chars,
            max_tokens_cap=config.max_tokens_cap,
            debug=config.debug,
        )

    def build_llm_provider(self, assistant_settings: Any) -> Any:
        """Provedor escolhido (fábrica de `llm.provider`). Sem cliente injetado, a fábrica cria o seu e é dona dele:
        o chamador fecha com `await provider.aclose()`. Consumido pela `chat-engine`; nenhuma rota desta feature gera
        texto."""
        from ..llm.provider import LLMDeps, build_provider

        deps = LLMDeps(
            vault=self.vault, notice_reader=self.notice_reader, limits=self.llm_limits(), client=self._llm_client,
            ollama_port=self.settings.assistant.ollama_port,
        )
        return build_provider(assistant_settings, deps)

    async def probe_local_provider(self) -> Any:
        """Sonda do Ollama a partir do container (tempo total 4 s). Qualquer falha é `reachable=False`."""
        if self._llm_probe is not None:
            return await self._llm_probe()
        from ..llm._base import new_client
        from ..llm.ollama import OllamaProvider
        from ..llm.provider import LLMDeps

        limits = self.llm_limits()
        owns = self._llm_client is None
        deps = LLMDeps(
            vault=self.vault, notice_reader=None, limits=limits,
            client=new_client(limits) if owns else self._llm_client, owns_client=owns,
            ollama_port=self.settings.assistant.ollama_port,
        )
        provider = OllamaProvider(deps)
        try:
            return await provider.probe()
        finally:
            await provider.aclose()

    def get_broker(self) -> Publisher:
        if self.broker is None:
            raise ApiError("broker_unavailable")
        return self.broker

    def get_index_broker(self) -> Publisher:
        """Publicadora da fila de indexação; ausente → 503 `index_queue_unavailable` (não `broker_unavailable`)."""
        if self.index_broker is None:
            raise ApiError("index_queue_unavailable")
        return self.index_broker

    async def close(self) -> None:
        self._gateway = None  # estado em memória do plano de controle morre com a API
        if self._chat is not None:
            await self._chat.shutdown()  # respostas em geração terminam `interrupted`, com o texto já gravado
        self.live.close_all()  # os fluxos SSE terminam com a API
        if self._vault is not None:
            self._vault.clear()  # a chave só existe na memória deste processo
        store, self._store = self._store, None
        if store is not None and not self._injected:
            try:
                await store.close()
            except Exception as exc:  # o encerramento nunca falha por causa do banco
                logger.warning("Falha ao fechar o banco no encerramento (%s).", type(exc).__name__)


def get_services(request: Request) -> Services:
    return request.app.state.services


async def get_store(request: Request) -> Any:
    """Dependência do FastAPI: `Depends(get_store)`."""
    return await get_services(request).get_store()


async def get_gateway(request: Request) -> Any:
    """Dependência do FastAPI: `Depends(get_gateway)` (rotas `gateway-engine` e de gestão local do gateway)."""
    return await get_services(request).get_gateway()


def get_broker(request: Request) -> Publisher:
    """Dependência do FastAPI: `Depends(get_broker)`."""
    return get_services(request).get_broker()


async def require_real_index(store: Any = Depends(get_store)) -> None:
    """Guarda das rotas do índice e da busca (FR-033): o app só serve um banco marcado como índice REAL.

    Consulta a marca (`index_scope`) a cada requisição, sem cache: `test` → 503 `index_test_scope`. Marca ausente,
    ilegível ou ambígua falha fechada → 503 `database_unavailable` (nunca serve). Nenhum texto do store sai na resposta.
    """
    from ..store import errors as store_errors

    try:
        scope = await store.get_index_scope()
    except store_errors.IndexScopeError:
        raise ApiError("database_unavailable") from None
    if scope.scope != "real":
        raise ApiError("index_test_scope")


def index_router(**kwargs: Any) -> APIRouter:
    """Roteador para TODA rota de índice ou de busca: já nasce com `require_real_index` (FR-033).

    Rotas novas do índice (fase 8 em diante) usam esta função em vez de `APIRouter(...)`; `build_v1_router` ainda
    recusa montar a API se uma rota de índice/busca ficar sem a guarda."""
    dependencies = list(kwargs.pop("dependencies", None) or [])
    return APIRouter(dependencies=[Depends(require_real_index), *dependencies], **kwargs)
