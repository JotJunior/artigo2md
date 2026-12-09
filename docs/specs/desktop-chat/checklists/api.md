# API Checklist: Aba "Assistente" no app desktop (desktop-chat)

**Purpose**: validar a qualidade dos requisitos de consumo da API (rotas, SSE, erros, limites, ponte Tauri). Valida o requisito escrito, nao a implementacao. Fontes de contrato: `chat-http.md`, `assistant-http.md`, `http-api.md`.
**Created**: 2026-12-08
**Feature**: [spec.md](../spec.md) | [contracts/tauri-commands.md](../contracts/tauri-commands.md)

## Contratos consumidos e veracidade

- [x] CHK001 - Cada rota consumida cita a fonte (contrato publicado ou codigo) numa tabela unica? [Completude, Spec "Contratos que esta feature consome"] {auto}
- [x] CHK002 - O que a API nao expoe esta listado (renomear, servir PDF, coordenadas do trecho, teto de custo) e a spec nao assume essas capacidades? [Completude, Spec "Lacunas conhecidas"] {auto}
- [x] CHK003 - Os nomes de comandos Tauri estao marcados como proposta, separados dos contratos HTTP? [Consistencia, Plan "Constitution Check V"; tauri-commands.md abertura] {auto}
- [x] CHK004 - O limite de `title` (1 a 200 caracteres) e citado pela spec como "limite do contrato", mas o contrato o marca `[PROPOSTA — a validar na implementacao]` e a busca em `src/artigo2md/api/` nao achou constante equivalente; o valor esta confirmado na API real? [Ambiguity, Spec §FR-005; chat-http.md linha 197] {auto} -> Resolvido: Decision 15 em research.md
- [x] CHK005 - O limite de `content` (1 a 4000, sem NUL nem controle alem de tab e quebra) confere com o codigo da API? [Consistencia, Spec §FR-009; `conversations.py` MAX_CONTENT_CHARS = 4000] {auto}

## Erros e codigos

- [x] CHK006 - Os codigos de erro tratados (`conversation_busy`, `project_archived`, `invalid_transition`, `assistant_unavailable`, `tools_not_supported`) tem comportamento de interface definido? [Cobertura, Spec §FR-013, FR-008, US5.5, Edge Cases] {auto}
- [x] CHK007 - Falhas de transporte (stack fora do ar, 401 `app_token_invalid`, 503 `assistant_not_configured`, `database_unavailable`, `index_test_scope`) tem mapeamento para catalogo do app? [Completude, Spec §FR-044] {auto}
- [x] CHK008 - Os motivos de `error`/`incomplete` (`max_tokens`, `refusal`, `tool_round_limit`, `empty_response`, `internal_error`) sao tratados e `incomplete` por rodadas nao e apresentado como falha do app? [Completude, Spec Edge Cases] {auto}
- [x] CHK009 - O que o app faz com um 422 `validation_failed` da API quando a validacao local passou (divergencia de regra entre cliente e servidor)? [Gap, Spec §FR-009, FR-005] {auto} -> Resolvido: Decision 15 em research.md
- [x] CHK010 - Ha requisito para 404 `not_found` em conversa apagada por outro cliente (gateway futuro) ou projeto removido? [Gap, chat-http.md erros 404] {auto} -> Resolvido: Decision 15 em research.md

## SSE e streaming

- [x] CHK011 - A lista de eventos esperados (`message_started`, `text_delta`, `tool_round`, `proposal_created`, `message_final`) e a regra de ignorar desconhecidos estao escritas? [Completude, Spec "Contratos" linha SSE; §FR-014] {auto}
- [x] CHK012 - `message_final` e definido como estado definitivo, sobrepondo o texto acumulado? [Clareza, Spec §FR-014; chat-http.md linha 278] {auto}
- [x] CHK013 - Esta definido o que fazer quando o fluxo acaba sem `message_final` (desconexao, `transport_lost`): reler `GET .../messages`, mostrar interrompida, ou ambos? [Ambiguity, Spec Edge Cases "Conexao perdida"; Plan "a interface relê messages"; chat-http.md linha 281] {auto} -> Resolvido: Decision 15 em research.md
- [x] CHK014 - Limites de buffer/quadro do parser SSE, `read_timeout` e prazo absoluto por geracao tem valores fixados? O plan os adia ("a fixar na implementacao"). [Gap, Plan "Endurecimento F5"; research Decision 12] {auto} -> Resolvido: Decision 18 (valores e testes; confirmacao final no spike 5.2 nao se aplica ao SSE)
- [x] CHK015 - O teto local de geracoes simultaneas (ponto de partida 4) esta registrado como requisito, dado que a spec diz que "o app permite varias conversas gerando" sem teto? [Conflict, Spec Edge Cases "Varias conversas gerando" x Plan F6] {auto} -> Resolvido: Decision 15 em research.md
- [x] CHK016 - O requisito de acrescimo por `text_delta` na ordem recebida e a meta de 1 s estao conectados a um teste com SSE falso? [Mensurabilidade, Spec §FR-010, SC-001; Plan "SC-001 mantida"] {auto}

## Operacoes de escrita e idempotencia

- [x] CHK017 - A confirmacao e idempotente e SC-010 limita a no maximo um job, com teste contra stack isolada? [Mensurabilidade, Spec §FR-032, SC-010; Plan chat_roundtrip.rs] {auto}
- [x] CHK018 - O cancelamento e idempotente e so por acao explicita? [Clareza, Spec §FR-012; chat-http.md linhas 291-292] {auto}
- [x] CHK019 - `PUT /v1/assistant/settings` preserva `remote_model` e `local_model` e e serializado? [Consistencia, tauri-commands.md `assistant_provider_set`; Plan "Mutex no ler-e-regravar"] {auto}
- [ ] CHK020 - O requisito do guarda de nomes de comando (palavras barradas como `delete`, `cancel`) esta justificado e verificavel, ou e restricao oculta que pode conflitar com nomes futuros? [Assumption, tauri-commands.md "Regras do nucleo"] {humano}

## Ponte Tauri e acesso a documentos

- [x] CHK021 - A fronteira de caixa (argumentos camelCase, saidas snake_case) e a validacao de contrato por fixtures estao descritas? [Consistencia, Plan "Convencoes de Borda"] {auto}
- [x] CHK022 - O acesso ao PDF recebe so `document_id` e o caminho vem da API, nunca da interface? [Completude, research Decision 4; Plan Summary] {auto}
- [x] CHK023 - `MAX_PDF_BYTES` tem valor decidido? O plan cita 50 MB como ponto de partida a confirmar com PDF real. [Gap, research Decision 4] {auto} -> Resolvido: Decision 18 (50 MB como valor decidido; confirmacao com PDF real no spike 5.2)
- [x] CHK024 - O requisito de paginacao da lista de conversas e das mensagens define o tamanho de pagina padrao do app (a API aceita 1..500, padrao 100)? [Gap, Spec §FR-004] {auto} -> Resolvido: Decision 15 em research.md
- [ ] CHK025 - A dependencia da constante `DEFAULT_CHAT_TITLE` para reconhecer conversa sem titulo e aceitavel como acoplamento ao codigo da API, ou deve virar campo no contrato (mudanca na chat-engine)? [Risco, Spec "Lacunas" 1] {humano}

## Notes

- Itens `{auto}` ja resolvidos pelo agente com citacao; `[Gap]`/`[Ambiguity]`/`[Conflict]` seguem para follow-up.
- Itens `{humano}` aguardam o dono do produto.
- Destino: CHK004, CHK013, CHK015 vao para `/clarify` ou decisao no backlog; CHK009, CHK010, CHK014, CHK023, CHK024 viram tarefas de definicao/fixacao de valor.
