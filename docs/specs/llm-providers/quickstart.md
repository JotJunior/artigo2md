# Quickstart: Camada única de LLM do assistente (llm-providers)

**Feature**: `llm-providers` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

Cenários de verificação. Sem rede e sem chave real, salvo os marcados como opt-in. Rodar com `uv run pytest`; o app
com `cargo test --locked` (em `desktop/src-tauri`) e `npm test` (em `desktop/`).

## 1. Pedido remoto simples (US1, FR-001, FR-002)

1. Montar `AnthropicProvider` com `FakeAnthropicServer` → 2. entregar uma chave de teste ao `CredentialVault` →
3. registrar o aceite da versão atual → 4. `generate` com uma mensagem de usuário.
**Expected**: texto, `finish_reason=end_turn`, uso `complete`; o pedido capturado vai para
`https://api.anthropic.com/v1/messages` com `anthropic-version: 2026-10-21` e sem `temperature`/`top_p`/`top_k`.

## 2. Recusas sem conexão (US1, SC-001)

1. Com o guarda de rede dos testes (`tests/network_guard.py`, provado em `tests/test_llm_network_guard.py`) ativo → 2. pedir sem aceite; depois com aceite e
sem chave; depois com aceite de versão antiga.
**Expected**: `notice_not_accepted`, `key_missing`, `notice_not_accepted`; zero conexões abertas.

## 3. Chave nunca exposta (US2, SC-002)

1. Chave de teste reconhecível → 2. fluxo completo pela API de teste (entrega, pedido com sucesso, 401 do provedor
falso com a chave no corpo, troca, remoção) → 3. procurar o valor literal no repositório, no despejo do banco de
teste, nos logs capturados e nas respostas HTTP.
**Expected**: zero ocorrências; o 401 vira `key_rejected` com a chave mascarada.

## 4. Entrega só do app (US2-7, FR-028)

1. `PUT /v1/assistant/credential` sem token, com token errado, com `Origin` e com `Host` externo.
**Expected**: 401, 401, 403, 400; nada entregue. Com token certo e sem `Origin`: 200 com `suffix`, sem a chave.
Reiniciar a app de teste: disponibilidade com `credential_not_delivered`.

## 5. Streaming, cancelamento e queda (US3, SC-003)

1. Servidor falso emite N deltas com pausas → 2. consumir o fluxo.
**Expected**: o primeiro `TextDelta` chega antes do último ser emitido; concatenação igual ao `generate`.
Cancelar no meio: `Final(cancelled)`, uso `partial`, custo `unavailable`. Queda sem `message_stop`:
`Final(error=interrupted)` com o texto já entregue.

## 6. Ferramentas (US4)

1. Pedido com uma ferramenta → 2. servidor falso emite `tool_use` com `input_json_delta` em três partes.
**Expected**: um único `ToolCall` com argumentos completos, `finish_reason=tool_use`. JSON quebrado:
`invalid_tool_call`, texto bruto só no logger de diagnóstico. Modelo local com suporte `unknown`:
`tools_not_supported` antes de conectar.

## 7. Custo (US5, SC-004)

1. Massa de respostas falsas: Haiku 5.5 com prompt de 100.000 e de 100.001 tokens (contando leituras e escritas de
cache), Haiku 4.5, modelo fora da tabela, uso parcial, `service_tier` `priority` ou `batch`, `speed` `fast`, `inference_geo` diferente de `global` (todos viram `unknown`), modo local.
**Expected**: valores iguais ao recálculo independente com a tabela da research D4; `unknown`, `unavailable` e
`local_zero` onde cabem; nenhum zero ou estimativa no lugar errado. Entrada de preço sem `source_url` faz a carga
falhar.

## 8. Ollama: diagnóstico e guia (US6, SC-006)

1. No app, simular as cinco situações (executável ausente; porta fechada; `/api/tags` vazio; pronto; outro serviço na
porta) → 2. diagnosticar. 3. Trocar a porta em Configurações > Assistente local (campo "Porta do Ollama") por uma
porta de um Ollama simulado e por uma sem resposta.
**Expected**: estado certo em cada caso em até 5 s, inclusive com a porta sem resposta; guia com fonte em cada passo e
sem abrir navegador. Só a porta configurada é consultada; porta sem resposta com o executável presente dá "instalado e
parado" e a dica para conferir a porta; valor fora de 1 a 65535 ou com endereço é recusado.

## 9. Modo local sem conexão externa (US6-5, US6-8)

1. `OllamaProvider` com `FakeOllamaServer` → pedido, streaming e cancelamento.
**Expected**: mesma suíte de contrato do cenário 1/5/6 passa; único destino `host.docker.internal:<porta configurada>` (11434 por padrão); custo
`local_zero`. Sonda do container falhando: disponibilidade `local_provider_unreachable_from_runtime`, mensagem em
português, sem sugestão de expor o Ollama.

## 10. Disponibilidade e escolha (US7)

1. Percorrer chave × aviso × estados do Ollama; trocar o provedor e reiniciar a app de teste.
**Expected**: estados e `missing` corretos; escolha persistida; remover a chave com remoto escolhido deixa
`unavailable`, sem trocar para o local.

## 11. Nada muda fora do assistente (SC-009)

1. Rodar a suíte existente sem chave e sem Ollama; `artigo2md doctor`; importar `artigo2md.cli` e conferir que
`artigo2md.llm` e `httpx` não foram importados.
**Expected**: suíte existente verde sem alteração.

## 12. Roundtrip End-to-End (opt-in `ARTIGO2MD_STACK=1`)

1. Subir a stack com `ARTIGO2MD_API_APP_TOKEN` → 2. chamar de verdade `PUT/GET/DELETE /v1/assistant/credential`,
`PUT /v1/assistant/notice-acceptance`, `GET/PUT /v1/assistant/settings`, `GET /v1/assistant/availability` e
`GET /v1/assistant/local-provider` → 3. comparar cada payload real com `contracts/assistant-http.md`.
**Expected**: formatos iguais ao contrato; nenhum log do container contém a chave.

## 13. Provedores reais (opt-in)

- `ARTIGO2MD_ANTHROPIC=1` com a chave do operador: pedido simples, streaming e ferramenta; registrar o `usage` real
  observado para conferir em campo os campos de `usage` já confirmados na documentação (research D4, 2026-12-02), inclusive o valor real de `inference_geo`.
- `ARTIGO2MD_OLLAMA=1` com `ARTIGO2MD_STACK=1`: sonda do container em cada runtime disponível; registrar o resultado
  observado (research D7), sem mudar o comportamento.

## Resultado da verificação (FASE 7, 2026-12-02)

Totais: `uv run pytest` 2057 passed, 102 skipped; `cargo test --locked` (desktop/src-tauri) 617 passed na suíte da
biblioteca (mais 2 e 14 passed e 1 ignored nos binários e testes de integração); `npm test` (desktop) 560 passed
(29 arquivos). Os pulados do pytest são os opt-in (`ARTIGO2MD_STACK=1`, `ARTIGO2MD_SLOW=1`).

| # | Cenário | Resultado | Testes que cobrem |
|---|---------|-----------|-------------------|
| 1 | Pedido remoto simples | passa | `tests/test_llm_contract.py::test_resposta_simples`; `tests/test_llm_anthropic.py` (cabeçalhos, destino, sem `temperature`/`top_p`/`top_k`) |
| 2 | Recusas sem conexão | passa | `tests/test_llm_network_guard.py::test_pedidos_sem_aviso_sem_chave_e_com_aviso_antigo_nao_abrem_conexao`; `tests/test_llm_contract.py::test_aviso_vem_antes_da_chave_no_remoto` |
| 3 | Chave nunca exposta | passa | `tests/test_api_assistant.py::test_scenario_3_the_key_never_appears_anywhere`; `tests/test_llm_anthropic.py::test_401_com_a_chave_no_corpo_vira_key_rejected_mascarada`; `tests/test_llm_credentials.py`; busca do valor literal (7.5.4) |
| 4 | Entrega só do app | passa | `tests/test_api_assistant.py` (`test_every_route_refuses_missing_and_wrong_token_with_401`, `test_writes_refuse_any_origin_even_with_the_right_token`, `test_external_host_is_refused_with_400`, `test_scenario_4_restart_forgets_the_key`) |
| 5 | Streaming, cancelamento e queda | passa | `tests/test_llm_contract.py` (`test_streaming_equivale_ao_generate`, `test_primeiro_pedaco_chega_antes_do_ultimo_ser_emitido`, `test_cancelamento`, `test_um_unico_final_por_geracao_em_todos_os_desfechos`) |
| 6 | Ferramentas | passa | `tests/test_llm_anthropic.py` (`test_ferramenta_em_tres_partes_vira_um_unico_toolcall`, `test_json_quebrado_e_nao_objeto_viram_invalid_tool_call`); `tests/test_llm_contract.py::test_ferramenta_sem_suporte_e_recusada_antes_do_chat` |
| 7 | Custo | passa | `tests/test_llm_pricing.py` (faixas de 100.000 e 100.001 tokens, Haiku 4.5, modelo fora da tabela, uso parcial, nível de serviço, `local_zero`, fonte obrigatória) |
| 8 | Ollama: diagnóstico e guia | passa | Rust: `assistant::ollama` (cinco situações, teto de 5 s) e `assistant::guide` (`steps_follow_the_diagnosed_state`, fonte em cada passo, sem rede); interface: `desktop/tests/assistant-settings.test.ts`, `desktop/tests/assistant.test.ts`; conferência visual com Chrome headless e IPC simulado (6.3.4) |
| 9 | Modo local sem conexão externa | passa | `tests/test_llm_ollama.py` (suíte de contrato com `FakeOllamaServer`, sonda do container); `tests/test_llm_network_guard.py::test_destino_unico_do_modo_local_com_proxy_do_ambiente` |
| 10 | Disponibilidade e escolha | passa | `tests/test_llm_availability.py` (`test_removed_key_with_remote_chosen_is_unavailable_and_does_not_fall_back_to_local`, `test_choice_persists_across_restarts_and_is_never_changed_by_availability`) |
| 11 | Nada muda fora do assistente | passa | `tests/test_llm_isolation.py`; `tests/test_api_assistant.py::test_importing_the_api_or_serving_other_routes_does_not_load_the_llm_layer`; `uv run artigo2md doctor` com saída no formato anterior (`cli.py` sem alteração); as alterações em testes preexistentes só ampliam listas (ids do fake store, contrato do assistente, códigos de erro, nomes proibidos em log, migração 0004), nenhuma asserção foi afrouxada |
| 12 | Roundtrip ponta a ponta (`ARTIGO2MD_STACK=1`) | passa (2026-12-03) | `tests/test_api_assistant.py::test_real_stack_roundtrip_matches_the_contract_and_the_container_log_has_no_key` contra a stack real (Docker Desktop 29.9.2, imagem da API reconstruída com `stack/up.sh --atualizar-imagens`, migrações 0001 a 0004 aplicadas): 1 passed |
| 13 | Provedores reais (opt-in) | **manual - operador** | `ARTIGO2MD_ANTHROPIC=1 uv run pytest -s tests/test_llm_anthropic_real.py` com a chave do operador em `ANTHROPIC_API_KEY` (7.2.1); nenhum teste lê `ARTIGO2MD_OLLAMA` (7.2.2) |

Critérios de sucesso: SC-001 (cenário 2), SC-002 (cenário 3 e 7.5.4), SC-003 (cenário 5), SC-004 (cenário 7),
SC-005 (`tests/test_llm_contract.py`, o fixture `backend` roda a mesma suíte para o provedor remoto e o local
simulados: cenários 1, 5, 6 e 9), SC-006 (cenário 8), SC-008 (suíte padrão sem rede nem chave: `tests/network_guard.py`
e `tests/test_llm_network_guard.py`; hoje não existe teste que dependa da API real ou do Ollama real, então a parte
"só executam com a variável definida" vale por ausência, ver cenário 13), SC-009 (cenário 11). SC-007 fica para a
`desktop-chat` ou um teste de usabilidade com o operador (CHK012).
