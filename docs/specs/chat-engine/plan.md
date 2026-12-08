# Implementation Plan: Assistente do acervo na API (chat-engine)

**Feature**: `chat-engine` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

## Summary

Implementar o assistente do acervo dentro da API da stack (`src/artigo2md/api/`), sobre a camada de LLM já entregue
(`artigo2md.llm`, contrato `docs/specs/llm-providers/contracts/llm-interface.md`) e a busca híbrida já entregue
(`SearchService`, contrato `docs/specs/document-index/contracts/http-index.md`). Conversas, mensagens, trechos
recuperados, citações, chamadas de ferramenta e propostas ficam no Postgres da stack (migração nova `0006_chat.sql`).
A pergunta é um `POST` que responde em SSE; a geração roda numa tarefa própria do `ChatEngine`, que conduz o ciclo de
ferramentas (buscar trechos, estatísticas, trecho vizinho, propor ação), confere citações (`[ref:N]`) e números no
servidor e entrega a conferência como anotações no evento final, sem reescrever o texto transmitido. Ações só viram
propostas; executar exige a rota de confirmação, que reutiliza o mesmo código do pedido manual de job numa transação
atômica com a proposta. As rotas novas usam o token do app e as guardas existentes e são conferidas pelo teste de
cobertura de contrato. Decisões em [research.md](research.md).

## Technical Context

**Language/Version**: Python ≥ 3.10 (`pyproject.toml`, `requires-python`)
**Primary Dependencies**: FastAPI/Starlette e Pydantic (já no grupo `api`), asyncpg (store), `artigo2md.llm` (httpx,
só pela API). Nenhuma dependência nova (research, Decision 18)
**Storage**: Postgres da stack, migração `src/artigo2md/store/migrations/0006_chat.sql` (FR-002)
**Testing**: `uv run pytest`; `tests/fake_store.py`, `tests/fake_llm.py`, `tests/network_guard.py`; integração com
`ARTIGO2MD_STACK=1`/`ARTIGO2MD_DB_TESTS=1` no Compose isolado (`tests/stack_isolation.py`)
**Target Platform**: container da API em `stack/` (loopback `127.0.0.1`), consumida pelo app desktop (cliente nativo) (fonte: `docs/briefing.md` e `docs/constitution.md`, Princípio I; `CLAUDE.md`, mapa do repositório)
**Project Type**: web-service (API local existente)
**Performance Goals**: SC-006 — primeiro pedaço ao cliente em até 500 ms depois de chegar do provedor; cancelamento em
até 2 s (requisito fechado pelo dono do produto, `dec-061`, CHK012, com teste de regressão nas tarefas 10.1 e 10.2; valores medidos em research Decision 19, "Valores medidos")
**Constraints**: só pergunta, histórico e trechos saem da máquina (Princípio I, Exceção A); teto do pedido
`ARTIGO2MD_LLM_MAX_REQUEST_CHARS` (200 000); limites novos `[PROPOSTA]` na research, Decision 13; nada de conteúdo em
log (FR-028); uma geração por conversa; um único processo da API (premissa existente, research Decision 2)
**Scale/Scope**: uso pessoal local; 9 rotas novas, 6 tabelas novas, 4 ferramentas

## Constitution Check

*GATE: Deve passar antes do Phase 0. Re-checar apos Phase 1.*

| Principio | Status | Notas |
|-----------|--------|-------|
| I. Processamento local, com exceções declaradas | PASS | Só a Exceção A é usada: provedor remoto depois de chave e aviso (`compute_availability` antes de qualquer chamada, FR-004); ao provedor vão só pergunta, histórico (texto) e trechos recuperados, nunca arquivo nem Markdown completo (nenhuma ferramenta lê o Markdown; FR-028). Ollama: nada sai. Custo real por mensagem e por conversa (FR-020). Sem telemetria. Nenhuma porta nova (rotas na API existente em loopback). A Exceção B é da `chat-gateway`: aqui só o modo `read_only` (FR-026) |
| II. Dependências com licença permissiva | PASS | Nenhuma dependência nova; Pydantic substitui `jsonschema` (research, Decision 1, 18) |
| III. Mensagens em português | PASS | Erros novos (`conversation_busy`, `assistant_unavailable`), avisos, resultados de erro de ferramenta, prompt de sistema e motivos de proposta em português (FR-036) |
| IV. Testes antes do commit | PASS | Cenários de [quickstart.md](quickstart.md) em `uv run pytest` sem rede; integração atrás de `ARTIGO2MD_STACK=1`/`ARTIGO2MD_DB_TESTS=1`; o app desktop não é tocado nesta feature |
| V. Veracidade de dados (NON-NEGOTIABLE) | PASS | Fatos existentes citam código/contrato; nomes e valores novos marcados como decisão ou `[PROPOSTA]`; o próprio produto aplica o princípio: citações conferidas por igualdade de `ref`, números conferidos contra resultados de ferramenta, páginas nunca deduzidas (FR-016 a FR-018) |

**Re-check pós-design (Etapa 7)**: PASS. O design não cria serviço, processo, porta nem banco novo; a única camada nova é
o pacote `api/chat/` dentro da API. A tarefa assíncrona por geração e o registro em memória seguem o precedente de
estado de processo já existente (`LiveHub`, `inflight`). A separação da criação de job em função compartilhada reduz
duplicação em vez de aumentá-la. Nenhuma violação a justificar.

## Project Structure

### Documentation (this feature)

```
docs/specs/chat-engine/
├── spec.md
├── plan.md              # este arquivo
├── research.md          # Phase 0
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1
└── contracts/
    ├── chat-http.md     # rotas /v1/conversations, SSE, erros
    └── chat-tools.md    # ferramentas, ciclo de geração, prompt de sistema
```

### Source Code (repository root)

```
src/artigo2md/
├── api/
│   ├── chat/                      # NOVO — só importado pela rota de conversas (importação tardia de artigo2md.llm)
│   │   ├── __init__.py
│   │   ├── engine.py              # ChatEngine: registro de gerações, tarefa por pergunta, fila SSE, cancelamento
│   │   ├── cycle.py               # ciclo provedor → ferramentas → provedor; mapeamento de estados (Decision 16)
│   │   ├── tools.py               # modelos Pydantic, ToolDefinition, validação e execução das 4 ferramentas
│   │   ├── prompt.py              # prompt de sistema fixo e montagem/recorte do histórico (Decision 7)
│   │   ├── verify.py              # conferência de citações [ref:N] e de números (Decisions 3 e 4) — lógica pura
│   │   ├── cost.py                # agregação de MessageCost por resposta e totais da conversa (Decision 12)
│   │   └── serialize.py           # *_to_json de Conversation, Message, Annotations, ActionProposal
│   ├── job_requests.py            # NOVO — criação + publicação de job compartilhada (rota manual e propostas)
│   ├── routes/
│   │   ├── conversations.py       # NOVO — 9 rotas de contracts/chat-http.md
│   │   ├── jobs.py                # ALTERADO — enqueue_document passa a usar job_requests
│   │   └── __init__.py            # ALTERADO — inclui conversations.router
│   ├── deps.py                    # ALTERADO — Services ganha `chat` (ChatEngine sob demanda)
│   ├── errors.py                  # ALTERADO — conversation_busy, assistant_unavailable
│   └── settings.py                # ALTERADO — ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS, ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS
└── store/
    ├── migrations/0006_chat.sql   # NOVO — 6 tabelas chat_* (data-model.md)
    ├── models.py                  # ALTERADO — dataclasses Conversation/ChatMessage/RetrievedPassage/...
    ├── errors.py                  # ALTERADO — ConversationNotFoundError, GenerationActiveError, ProposalStateError
    └── repository.py              # ALTERADO — operações da tabela "Repositório" de data-model.md

tests/
├── fake_store.py                  # ALTERADO — paridade das operações novas
├── fake_llm.py                    # reutilizado (roteiros com tool_use)
├── test_chat_verify.py            # NOVO — SC-001, SC-002 (lote de 50 respostas cada)
├── test_chat_tools.py             # NOVO — validação, teto, escopo, injeção (SC-003, SC-004)
├── test_chat_cycle.py             # NOVO — rodadas, estados, custo, recorte de histórico
├── test_api_conversations.py      # NOVO — rotas, SSE, cancelamento, concorrência, propostas, read_only
├── test_api_contract_coverage.py  # ALTERADO — lê docs/specs/chat-engine/contracts/chat-http.md
└── test_fake_store_parity.py      # ALTERADO — cenários das operações novas
```

**Structure Decision**: o assistente fica dentro da API existente, num subpacote `api/chat/` com a lógica de geração e
conferência separada das rotas (a conferência em `verify.py` é pura e testável sem banco nem provedor). `artigo2md.llm`
continua importado só pela API e de forma tardia (padrão de `routes/assistant.py`); nenhum módulo novo importa torch,
sentence-transformers, docling ou pymupdf4llm (`tests/test_api_isolation.py`, `tests/test_llm_isolation.py`).

## Convencoes de Borda

| Camada | Case style | Validacao | Fonte da verdade |
|--------|------------|-----------|------------------|
| DB columns (Postgres) | snake_case | CHECK + FK na migração | `src/artigo2md/store/migrations/0006_chat.sql` (data-model.md) |
| Store (dataclasses Python) | snake_case (mesmos nomes das colunas) | `__post_init__` como em `models.py` | `src/artigo2md/store/models.py` |
| API payload (request/response JSON e `data:` do SSE) | snake_case, inglês | Pydantic `extra="forbid"` na entrada; `*_to_json` à mão na saída | `contracts/chat-http.md` |
| Argumentos de ferramenta (modelo → API) | snake_case | `model_validate` do modelo Pydantic da ferramenta | `contracts/chat-tools.md` |
| URL path/query | segmentos em minúsculas, `{conversation_id}`/`{proposal_id}` inteiros; query `limit`/`offset`/`project_id` | `Path(gt=0)`/`Query` do FastAPI | `contracts/chat-http.md` |
| Cliente (app desktop, `desktop-chat`) | snake_case (consome o JSON como está) | fora desta feature | `contracts/chat-http.md` |

**Mapper layer (DB ↔ JSON)**: sem ORM. `repository.py` converte linhas em dataclasses (`_row_to_*`, padrão
existente) e `api/chat/serialize.py` converte dataclasses em JSON com os mesmos nomes; o teste de contrato confere os
campos serializados contra `chat-http.md`, como `test_api_contract_coverage.py` já faz com a tabela "Representações".

**Validação**: na entrada (Pydantic nas rotas e nas ferramentas). Não há Zod: o consumidor é o app desktop.

## Segurança (obrigações herdadas e controles novos)

| Id | Risco | Controle |
|----|-------|----------|
| CE-SEC-01 | Injeção indireta pelos trechos (LLM01; `llm-providers` SEC-06; `http-index.md` "`text` é conteúdo não confiável") | Trechos só como resultado de ferramenta em JSON serializado com `content_notice`; prompt de sistema com as regras 4 e 5; nenhuma ferramenta executa ação (FR-014; research D6) |
| CE-SEC-02 | Argumentos de ferramenta hostis (LLM05/LLM06) | `model_validate` estrito antes de executar; nome fora da lista → erro; escopo conferido no servidor (`out_of_scope`); erro cita só o nome do campo (FR-012) |
| CE-SEC-03 | Laço de ferramentas e custo (LLM10) | Limite de rodadas, de chamadas por rodada, de propostas por resposta e de caracteres por resultado (research D13) |
| CE-SEC-04 | Ação sem consentimento (ASI02/ASI09, "excessive agency") | Proposta só `pending`; execução só por `POST .../confirm` com token e sem `Origin`; idempotente; revalidação na confirmação (FR-022 a FR-025, FR-029) |
| CE-SEC-05 | Vazamento de conteúdo em log (LLM02) | Logger só com ids/estados/códigos; teste de higiene de log |
| CE-SEC-06 | Acesso indevido às conversas (A01) | Token do app em todas as rotas (comparação em tempo constante, `tokens_match`); escrita recusa `Origin`; `HostGuard`/`OriginGuard`/`BodyGuard` |
| CE-SEC-07 | Exibição de conteúdo não confiável (XSS na `desktop-chat`) e exfiltração por recurso remoto montado pelo modelo (imagem Markdown com o conteúdo na URL; LLM01/LLM05, Princípio I) | Contrato marca `passage.text`, `reason` **e o texto da resposta** (`content`, `text_delta`) como não confiáveis para tela: sem HTML/script e sem carregar recurso remoto (dever do consumidor, mesma regra de `http-index.md`; gate owasp-security da onda-003) |
| CE-SEC-09 | Citação `verified` lida como "fato confirmado" (ASI09/LLM09) | Contrato define `verified` = trecho recuperado na conversa; cliente mostra o trecho para conferência |
| CE-SEC-10 | `chat-gateway` com o token do app teria poder de confirmar propostas de conversas `full` (ASI03) | Fora desta feature: registrado como obrigação da `chat-gateway` — não usar o token do app do desktop; usar credencial própria restrita a conversas `read_only` (atribuída à `chat-gateway` pelo dono do produto, `dec-062`) |
| CE-SEC-08 | Banco de teste servindo o app | `require_real_index` na pergunta e na confirmação (research D14) |

## Fases de implementação (para o `create-tasks`)

1. **Store**: migração `0006_chat.sql`, dataclasses, erros, operações e paridade do fake.
2. **Lógica pura**: `verify.py` (citações e números), `cost.py`, `prompt.py` (recorte do histórico), modelos das
   ferramentas — com os testes de SC-001/SC-002.
3. **Job compartilhado**: `api/job_requests.py` e refatoração de `enqueue_document` sem mudar o contrato de jobs
   (testes atuais de `tests/test_api_jobs.py` seguem verdes).
4. **Ferramentas e ciclo**: `tools.py`, `cycle.py`, `engine.py` com provedor simulado.
5. **Rotas e SSE**: `routes/conversations.py`, erros novos, configuração nova, registro no `v1_router`.
6. **Contrato e cobertura**: `test_api_contract_coverage.py` lendo `chat-http.md`; marca `> **Implementada**` por rota.
7. **Integração [stack]**: roundtrip end-to-end e reinício (quickstart, cenários 4 e 12); medição de SC-006.

## Complexity Tracking

Nenhuma violação de constitution a justificar.
