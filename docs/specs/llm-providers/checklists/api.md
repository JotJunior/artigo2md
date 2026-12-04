# API Checklist: Camada única de LLM do assistente (llm-providers)

**Purpose**: Validar a qualidade dos requisitos de interface (interface Python única, rotas `/v1/assistant`, comandos Tauri, contratos com Anthropic e Ollama).
**Created**: 2026-12-02
**Feature**: [spec.md](../spec.md)

## Interface única e erros

- [x] CHK029 - A interface define entrada, saída, motivo de término e uso para os modos com e sem streaming? [Completude, Spec FR-001; Contracts llm-interface `LLMProvider`/`Generation`] {auto}
- [x] CHK030 - Todo erro tipificado de FR-009 tem código, mensagem em português e a regra de que a camada não repete o pedido? [Completude, Spec FR-009; Data-model entidade LLMError, coluna "Repete?" = não em todos] {auto}
- [x] CHK031 - Há um e somente um evento final por geração, inclusive em cancelamento e queda? [Clareza, Contracts llm-interface regra 3 e 5] {auto}
- [x] CHK032 - O mapeamento de cada evento SSE da Anthropic para o formato único é exaustivo (incluindo `ping`, `error` e fim sem `message_stop`)? [Completude, Contracts llm-interface "Mapeamento Anthropic"] {auto}
- [x] CHK033 - O mapeamento do Ollama cobre texto, ferramentas, término e conexão caída? [Completude, Contracts llm-interface "Mapeamento Ollama"] {auto}
- [x] CHK034 - Respostas HTTP 402 (`billing_error`), 403 e 529 (`overloaded_error`) da Anthropic caem em `provider_error` genérico; o requisito diz se o usuário precisa de mensagem distinta (saldo esgotado, serviço sobrecarregado)? [Ambiguity, Research D2 tabela de erros (S6); Contracts llm-interface "demais → provider_error"] {humano} **Decidido pelo operador em 2026-12-03:** sim, mensagem própria para cada caso. 402 `billing_error` → `insufficient_credit`, 403 `permission_error` → `permission_denied` e 529 `overloaded_error` → `provider_overloaded`, decididos pelo status mesmo com corpo ilegível e também mapeados no `event: error` do fluxo (`llm/anthropic.py`, `llm/errors.py`, testes em `tests/test_llm_anthropic.py`).
- [x] CHK035 - As capacidades por modelo (ferramentas, streaming) têm valor para o caso de fonte ausente? [Edge case, Spec FR-014; Research D8: ferramentas `unknown` leva a recusa explícita] {auto}

## Rotas HTTP

- [x] CHK036 - Cada rota de `/v1/assistant` tem método, corpo, resposta de sucesso e códigos de erro documentados? [Completude, Contracts assistant-http] {auto}
- [x] CHK037 - A autorização por rota (token do app, recusa de `Origin`) está tabelada? [Completude, Contracts assistant-http "Autorização"] {auto}
- [x] CHK038 - "Indisponível" é estado e não erro (nunca 5xx por falta de chave ou Ollama)? [Clareza, Contracts assistant-http `GET /availability`; Spec FR-024] {auto}
- [x] CHK039 - Há requisito de comportamento quando o token do app não está configurado? [Edge case, Contracts assistant-http: 503 `assistant_not_configured`, resto da API normal] {auto}
- [x] CHK040 - As operações idempotentes (remoção da chave) têm resposta definida para repetição? [Cobertura, Contracts assistant-http `DELETE /credential`: "Idempotente"] {auto}
- [x] CHK041 - Versão de aviso divergente na aceitação tem resposta definida? [Edge case, Contracts assistant-http `PUT /notice-acceptance`: 409 `invalid_transition`] {auto}
- [x] CHK042 - Os formatos de borda (case, validação, fonte da verdade) estão definidos por camada? [Consistência, Plan "Convenções de Borda"] {auto}

## Custo e preços

- [x] CHK043 - A fórmula do custo e as categorias de token estão definidas com fonte? [Completude, Spec FR-015; Research D4 com fontes S1/S4 e `[a confirmar]` explícitos] {auto}
- [x] CHK044 - Os três resultados sem valor numérico (desconhecido, indisponível, zero local) são mutuamente exclusivos e nunca viram zero ou estimativa? [Consistência, Spec FR-017/FR-018 e US5 cenários 2-4] {auto}
- [x] CHK045 - A exigência de fonte e data em cada entrada de preço é verificável por validação na carga? [Mensurabilidade, Spec FR-016 e US5-6; Plan Convenções de Borda "validação na carga"] {auto}
- [x] CHK046 - Os campos `usage` marcados `[a confirmar]` (categorias de cache, `service_tier`) influenciam o cálculo; o requisito define que valor não confirmado leva a custo "desconhecido" em vez de aproximação? [Gap, Research D4; Plan "Riscos e mitigação" (custo cai em "desconhecido")] {auto} [fechado pela tarefa 1.1]

## Comandos do app

- [x] CHK047 - Cada comando Tauri tem entrada, saída e efeito, incluindo o caso Keychain indisponível e stack fora do ar? [Completude, Contracts desktop-assistant "Comandos"] {auto}
- [x] CHK048 - A reentrega da chave depois de reinício da stack tem gatilho definido? [Cobertura, Contracts desktop-assistant "Reentrega": após `/health` ok] {auto}

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- CHK046 e um `[Gap]` que se junta a tarefa de releitura de D4 no `create-tasks`; CHK034 aguarda decisao do dono do produto
