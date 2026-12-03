# Implementation Plan: Camada única de LLM do assistente (llm-providers)

**Feature**: `llm-providers` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

## Summary

Criar o pacote `src/artigo2md/llm/` com uma interface única de provedor (pedido, streaming, cancelamento,
ferramentas, uso e custo), dois adaptadores sobre `httpx` (Claude Haiku pela API da Anthropic, padrão; Ollama local,
opcional) e um provedor simulado para testes. A API da stack ganha as rotas `/v1/assistant` para receber a chave em
memória (entregue pelo app com token próprio), registrar o aceite do aviso, persistir a escolha do provedor, informar
a disponibilidade e sondar o Ollama de dentro do container. O app desktop guarda a chave no Keychain
(`security-framework`), entrega-a à API, diagnostica o Ollama e mostra um guia offline numa tela mínima das
Configurações. Todo valor externo (endereço, versão e erros da API, id do modelo, preços, licenças, endereço do
Ollama e de host por runtime) vem de fonte oficial lida em 2026-12-02 ([research.md](research.md), "Fontes").

## Technical Context

**Language/Version**: Python >= 3.10 no projeto, 3.13 na imagem da API (`pyproject.toml`, `stack/api/Dockerfile`);
Rust 1.90 e Svelte 5 + TypeScript no app (`desktop/src-tauri/Cargo.toml`, `desktop/README.md`)
**Primary Dependencies**: `httpx>=0.28,<0.29` acrescentado ao grupo `api` (já no lock pelo extra `dev`; licenças da
árvore na research D1); `security-framework` 3.7.0 no app (MIT OR Apache-2.0, research D5). FastAPI, `asyncpg`,
`reqwest` e `serde` já presentes. Sem SDK da Anthropic (research D1)
**Storage**: Postgres da stack via `artigo2md.store` (migração `0004_assistant.sql`: escolha do provedor e aceite do
aviso); chave só no Keychain (app) e em memória (API); tabela de preços versionada em `src/artigo2md/llm/pricing.json`
**Testing**: pytest com `httpx.MockTransport` (`tests/fake_llm.py`) e `tests/fake_store.py` (existente); opt-in
`ARTIGO2MD_ANTHROPIC=1`, `ARTIGO2MD_OLLAMA=1` e `ARTIGO2MD_STACK=1`; `cargo test --locked` com Keychain falso
(`KeyStore` trait) e Keychain real atrás de `ARTIGO2MD_KEYCHAIN=1`; `npm test` (vitest em `desktop/tests`)
**Target Platform**: API em container Linux da stack local; app nativo macOS Apple Silicon (`docs/briefing.md`)
**Project Type**: biblioteca interna da API + rotas HTTP locais + módulo do app desktop
**Performance Goals**: primeiro pedaço repassado assim que chega (sem acúmulo, SC-003); diagnóstico do Ollama em até
5 s (SC-006); sonda do container em até 4 s
**Constraints**: destinos fixos (`api.anthropic.com` e `host.docker.internal`, com a porta do Ollama padrão 11434 ou a configurada pelo usuário, FR-030); chave fora de disco, banco, log,
argumento e ambiente persistido; sem nova tentativa nem troca automática de provedor; mensagens em português;
`artigo2md.llm` nunca importado por `convert`, `serve`, `doctor` nem `worker`
**Scale/Scope**: monousuário; ~10 módulos Python novos, 1 migração, 1 arquivo de rotas, ~8 arquivos de teste Python;
1 módulo Rust com 5 arquivos, 1 componente Svelte, 1 módulo TS; `compose.yaml`, `stack/.env.example`, `up.sh`,
`stack/THIRD_PARTY_LICENSES.md`, README

Nenhum `NEEDS CLARIFICATION` restante. Nenhum eixo estrutural novo: linguagem, framework, persistência, arquitetura e
ambiente vêm do briefing, do roadmap e das decisões do operador dec-014 (arquitetura) e dec-015 (ambiente-alvo). As
escolhas desta etapa são de biblioteca dentro da stack decidida (`httpx`, `security-framework`) e de detalhe de
implementação.

## Constitution Check

*Gate antes do Phase 0 e re-checado depois do Phase 1.*

| Princípio | Status | Notas |
|-----------|--------|-------|
| I. Processamento local, Exceção A | PASS | Só pergunta, histórico e trechos de texto saem, e só para `api.anthropic.com`; conteúdo não textual recusado antes da conexão (FR-011). Aviso aceito e chave do usuário exigidos (FR-005). Custo real por mensagem (FR-015). Ollama em loopback, nunca exposto (FR-022); container o alcança por `host.docker.internal` ou o modo local fica indisponível (research D7). Sem telemetria: o SDK com `opentelemetry-api` foi descartado (research D1). Porta da API segue só em `127.0.0.1` |
| I. Exceção B | N/A | Fora do escopo (`chat-gateway`) |
| II. Licenças | PASS | `httpx` BSD-3-Clause e árvore permissiva; `certifi` MPL-2.0 transitiva, sem modificação, registrada (research D1); `security-framework` e dependências MIT OR Apache-2.0 (research D5); Ollama MIT (S10), serviço opcional do usuário, nunca dependência da stack; SDK `anthropic` não entra |
| III. Português | PASS | Mensagens de erro, disponibilidade, guia e tela em português; identificadores em inglês |
| IV. Testes antes do commit | PASS | Suíte sem rede e sem chave (FR-026); opt-in para provedores reais e stack; `cargo test` e `npm test` para o app |
| V. Zero fabricação | PASS | Cada valor externo cita fonte com data de consulta; lacunas sem fonte viram comportamento seguro ("desconhecido", recusa, "indisponível") e itens **[a confirmar]** com tarefa de releitura; contratos novos marcados como proposta |

## Project Structure

### Documentation (this feature)

```text
docs/specs/llm-providers/
├── spec.md
├── plan.md              # este arquivo
├── research.md          # decisões e fontes oficiais
├── data-model.md
├── quickstart.md
└── contracts/
    ├── llm-interface.md      # interface Python única
    ├── assistant-http.md     # rotas /v1/assistant
    └── desktop-assistant.md  # comandos Tauri e tela mínima
```

### Source Code (repository root)

```text
src/artigo2md/llm/                 # NOVO — só importado pela API
├── __init__.py
├── types.py                       # GenerationRequest, eventos, TokenUsage, MessageCost (data-model)
├── errors.py                      # LLMError + mensagens em português
├── provider.py                    # Protocol LLMProvider/Generation, build_provider
├── anthropic.py                   # adaptador Messages API + leitor SSE
├── ollama.py                      # adaptador /api/chat + leitor JSON por linha + sonda
├── pricing.py / pricing.json      # tabela de preços com fonte e data; cálculo em Decimal
├── credentials.py                 # CredentialVault (memória) + mascaramento
├── notice.py                      # NOTICE_VERSION e conteúdo mínimo do aviso
└── availability.py                # cálculo de disponibilidade
src/artigo2md/api/routes/assistant.py   # NOVO — rotas /v1/assistant
src/artigo2md/api/routes/__init__.py    # inclui o roteador novo
src/artigo2md/api/errors.py             # códigos app_token_invalid, assistant_not_configured, credential_invalid
src/artigo2md/api/settings.py           # ARTIGO2MD_API_APP_TOKEN, tempos-limite, ARTIGO2MD_LLM_DEBUG
src/artigo2md/api/deps.py               # Services ganha vault, provedores e repositório do assistente
src/artigo2md/store/migrations/0004_assistant.sql   # NOVO
src/artigo2md/store/repository.py, models.py        # leitura/gravação de settings e aceite
tests/fake_llm.py                       # NOVO — servidores falsos Anthropic/Ollama
tests/test_llm_contract.py, test_llm_anthropic.py, test_llm_ollama.py, test_llm_pricing.py,
tests/test_llm_credentials.py, test_api_assistant.py, test_llm_isolation.py   # NOVOS
tests/fake_store.py                     # métodos novos do repositório
stack/compose.yaml, stack/.env.example, stack/up.sh   # ARTIGO2MD_API_APP_TOKEN
stack/THIRD_PARTY_LICENSES.md           # árvore do httpx na imagem da API
pyproject.toml, uv.lock                 # httpx no grupo api
desktop/src-tauri/Cargo.toml, Cargo.lock      # security-framework =3.7.0
desktop/src-tauri/src/assistant/        # NOVO
├── mod.rs
├── keychain.rs                         # trait KeyStore + Keychain real + falso
├── delivery.rs                         # entrega/remoção na API, reentrega
├── ollama.rs                           # diagnóstico (5 estados)
├── guide.rs                            # passos do guia com fonte
└── commands.rs                         # comandos Tauri
desktop/src-tauri/src/lib.rs            # registra módulo e comandos
desktop/src-tauri/src/api_client.rs     # rotas /v1/assistant
desktop/src-tauri/src/stack/env_file.rs # gera/acrescenta o token
desktop/src/components/AssistantSettings.svelte   # NOVO — tela mínima
desktop/src/components/SettingsView.svelte        # inclui a seção
desktop/src/lib/assistant.ts            # NOVO — chamadas dos comandos
desktop/tests/assistant.test.ts         # NOVO
README.md, desktop/README.md            # seção do assistente (chave, Ollama, opt-ins)
```

## Convencoes de Borda

| Camada | Case style | Validação | Fonte da verdade |
|--------|------------|-----------|------------------|
| Colunas do Postgres | snake_case | CHECK + migração | `store/migrations/0004_assistant.sql` |
| Tipos Python (`artigo2md.llm`) | snake_case (dataclasses) | construtores validam | `data-model.md` |
| Payload HTTP `/v1/assistant` | snake_case | Pydantic `extra="forbid"` na entrada; serialização explícita na saída | `contracts/assistant-http.md` |
| Pedido/resposta Anthropic | snake_case do provedor | montagem e leitura explícitas em `llm/anthropic.py` | research D2 (S4, S5, S6) |
| Pedido/resposta Ollama | snake_case do provedor | montagem e leitura explícitas em `llm/ollama.py` | research D8 (S12) |
| Comandos Tauri (Rust ↔ Svelte) | snake_case nos campos (padrão `serde` atual do app) | `serde` no Rust; tipos TS em `lib/assistant.ts` | `contracts/desktop-assistant.md` |
| Arquivo `pricing.json` | snake_case | validação na carga | research D4 |

**Mapper layer**: o repositório converte linha → dataclass (padrão existente `_row_to_*`); as rotas convertem
dataclass → JSON com funções `to_json` explícitas; os adaptadores convertem do formato do provedor para o formato
único sem expor o formato do provedor ao consumidor.

**Validação**: entrada HTTP com Pydantic; respostas dos provedores validadas campo a campo (campo ausente ou de tipo
errado → `provider_error`, nunca valor inventado); roundtrip real no quickstart, cenário 12.

## Fluxos principais

1. **Subida da stack**: app sobe a stack → `/health` ok → lê a chave do Keychain → `PUT /v1/assistant/credential`
   com o token → API guarda em memória.
2. **Pedido remoto**: `chat-engine` → `build_provider` (escolha persistida) → portões (aviso, chave) → snapshot da
   chave → `POST https://api.anthropic.com/v1/messages` com `stream: true` → eventos no formato único → `Final` com
   uso e custo.
3. **Pedido local**: mesma interface → `POST http://host.docker.internal:<porta>/api/chat` → `Final` com custo
   `local_zero`.
4. **Diagnóstico**: app → executável/pacote → `127.0.0.1:<porta>/api/version` → `/api/tags` → (stack no ar)
   `GET /v1/assistant/local-provider` → estado + passo do guia.

## Cobertura de requisitos

| Requisito | Onde |
|-----------|------|
| FR-001, FR-007, FR-008, FR-010, FR-014 | `llm/provider.py`, adaptadores, `contracts/llm-interface.md` |
| FR-002, FR-013 | research D2/D3, `llm/anthropic.py`, `assistant_settings.remote_model` |
| FR-003, FR-004, FR-028 | research D5/D6, `assistant/keychain.rs`, `assistant/delivery.rs`, `llm/credentials.py`, rotas `credential` |
| FR-005, FR-006 | portões de `llm/provider.py`, `llm/notice.py`, tabela `assistant_notice_acceptances` |
| FR-009 | `llm/errors.py`, mapeamentos de `contracts/llm-interface.md`, research D11 |
| FR-011, FR-022 | destinos fixos na fábrica; validação de conteúdo; teste de isolamento de rede |
| FR-012 | research D12, mascaramento em `llm/credentials.py`, logger de diagnóstico |
| FR-015..FR-018 | research D4, `llm/pricing.py`, `pricing.json` |
| FR-019..FR-021 | research D9, `assistant/ollama.rs`, `assistant/guide.rs`, `AssistantSettings.svelte` (inclui o seletor do modelo local: `assistant_settings_get`, `assistant_local_model_set`; tarefa 1.7.5) |
| FR-023 | `llm/availability.py`, `GET /v1/assistant/availability` |
| FR-024 | importação preguiçosa; `test_llm_isolation.py`; quickstart cenário 11 |
| FR-025 | tabela `assistant_settings`; sem troca automática |
| FR-026 | `tests/fake_llm.py`; opt-ins |
| FR-027 | research D1, D5, S10; `stack/THIRD_PARTY_LICENSES.md` |
| FR-029 | research D7; sonda `local-provider`; `missing: local_provider_unreachable_from_runtime` |

## Riscos e mitigação

| Risco | Mitigação |
|-------|-----------|
| Nenhum runtime documenta alcance a serviço que escuta só em `127.0.0.1` do Mac (research D7) | Sonda real decide; modo local indisponível com mensagem clara, aceito pelo operador em dec-015; teste opt-in registra o observado |
| Campos de `usage` marcados **[a confirmar]** (research D4) | Tarefa de releitura de S1/S4 antes do cálculo; enquanto isso o custo cai em "desconhecido", nunca em valor errado |
| Preço muda depois de 2026-12-02 | Cada entrada traz `source_url` e `recorded_on`; atualização é mudança revisada do `pricing.json` |
| Valor de capacidade "ferramentas" do Ollama sem fonte (research D8) | Suporte `unknown` → recusa explícita até a confirmação no código-fonte oficial |
| Chave em `str` Python não pode ser zerada | Vida só em memória do processo; sem `repr`, sem serialização; descartada na remoção |
| Processo local malicioso troca a chave | Token do app em `stack/.env` (0600) + recusa de `Origin` |

## Segurança — achados do gate owasp-security (incorporados ao design)

Revisão de desenho (sem código) em 2026-12-02. Nenhum achado `critical` ou `high`. Os de severidade média foram
incorporados como requisitos de implementação:

| Id | Sev. | Achado | Medida incorporada |
|----|------|--------|--------------------|
| SEC-01 | média | Token do app passa por variável de ambiente do container: outro processo do mesmo usuário (ex.: via `docker inspect`) pode lê-lo, trocar a chave por outra conta, aceitar o aviso ou trocar o provedor sem o usuário (A01, ASI03) | O app compara o `suffix` de `GET /v1/assistant/credential` com o da chave do Keychain a cada `/health` ok e reentrega se divergir, registrando o evento no log do app (sem valores). Aceite do aviso e escolha de provedor só pelo app, por ação do usuário. Limite documentado: atacante com execução local como o usuário já lê os arquivos do acervo |
| SEC-02 | média | Cliente HTTP poderia herdar proxy, `.netrc` ou redirecionamento do ambiente e mandar a chave a outro destino (A02, API7) | `httpx.AsyncClient(trust_env=False, follow_redirects=False)`, verificação TLS ligada (padrão), destinos fixos da research D2/D7; teste que falha se algum outro host for chamado |
| SEC-03 | média | Resposta sem teto (linha SSE, objeto JSON por linha do Ollama, corpo de erro) permite esgotar memória; processo que ocupe a porta 11434 pode imitar o Ollama (A06, LLM10) | Teto por linha (1 MiB) e por resposta (16 MiB) nos leitores; acima do teto → `provider_error`/`local_unavailable`. O diagnóstico confere o formato de `/api/version` antes de dizer "pronto"; ocupação da porta por outro serviço vira "não alcançável" |
| SEC-04 | média | Sem teto de tamanho de pedido, a camada aceitaria enviar um Markdown inteiro disfarçado de trechos (Exceção A) e gerar custo alto (LLM10) | Teto configurável do texto total do pedido (`ARTIGO2MD_LLM_MAX_REQUEST_CHARS`, padrão 200 000 caracteres, escolha de design) e de `max_tokens` (padrão 4 096, teto 16 384 por configuração); acima → recusa tipificada antes da conexão |
| SEC-05 | baixa | Mensagem de erro do provedor pode ecoar trecho do pedido (LLM02) | Logger padrão registra só `status`, `type` e código; a mensagem do provedor vai mascarada ao consumidor e só aparece no logger de diagnóstico |
| SEC-06 | baixa | Argumentos de chamada de ferramenta vêm do modelo, que pode estar sob injeção indireta pelos trechos recuperados (LLM01, LLM05, LLM06) | A camada nunca executa ferramenta (FR-010) e só garante objeto JSON. Validar os argumentos contra o `input_schema`, tratar trechos como não confiáveis e limitar rodadas de ferramenta fica registrado como obrigação da `chat-engine` |
| SEC-07 | baixa | Modo de diagnóstico grava conteúdo no log do container, que o runtime guarda | Desligado por padrão; README avisa que liga gravação de conteúdo; chave sempre mascarada |
| SEC-08 | info | `remote_model`/`local_model` vão no corpo JSON | Validação de formato (`^[A-Za-z0-9._:-]{1,128}$`, regra do projeto); nunca entram em URL |

Controles já no desenho e conferidos: rotas `/v1/assistant` com token comparado em tempo constante e recusa de
`Origin` (CSRF e DNS rebinding também barrados por `OriginGuard`/`HostGuard`); falha ao ler o aceite = não aceito
(fail-closed); chave só em `Secret` (app) e `CredentialVault` (API); nenhuma nova tentativa automática.

## Complexity Tracking

Sem violações de princípio MUST a justificar.
