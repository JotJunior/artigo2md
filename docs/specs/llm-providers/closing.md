# Fechamento: llm-providers

**Feature**: `llm-providers` | **Data**: 2026-12-02 | **Tarefas**: 7.6.1 a 7.6.3 e 1.8.3 de [tasks.md](tasks.md)

## Estado

Implementação das FASES 1 a 6 concluída; FASE 7 concluída exceto o que depende do operador (7.2.1, 7.2.2 e o
cenário 12 do quickstart). Resultados e totais em "Resultado da verificação" do [quickstart.md](quickstart.md).

## Itens `{humano}` (decididos pelo operador em 2026-12-03)

| Item | Decisão |
|------|---------|
| CHK012 (requirements) | O teste de usabilidade de SC-007 é feito na `desktop-chat`, com o fluxo completo, pelo operador com 5 pessoas reais; o protocolo entra na spec da `desktop-chat` |
| CHK027 (requirements) | Os contratos `llm-interface`, `assistant-http` e `desktop-assistant` valem (marcados VALIDADO); mudanças entram pela spec da feature consumidora |
| CHK028 (requirements) | O conteúdo mínimo do aviso basta; o texto final é aprovado na `desktop-chat` e, se mudar, sobe `NOTICE_VERSION` |
| CHK034 (api) | Mensagem própria: 402 → `insufficient_credit`, 403 → `permission_denied`, 529 → `provider_overloaded` (implementado no fechamento, com testes) |
| CHK067 (security) | Risco residual aceito (atacante local com execução como o usuário; sufixo da chave comparável, SEC-01) |
| CHK078 (ux) | Avaliado no mesmo teste do CHK012, na `desktop-chat` |

## Conferências manuais do operador

- 7.2.1: `ARTIGO2MD_ANTHROPIC=1` com a chave do operador (pedido simples, streaming e ferramenta; registrar o `usage`
  real e o `inference_geo`). Nenhum teste automatizado lê essa variável hoje.
- 7.2.2: `ARTIGO2MD_OLLAMA=1` com `ARTIGO2MD_STACK=1` (sonda do container em Docker Desktop, OrbStack e colima;
  registrar o resultado na research D7). Idem: nenhum teste lê `ARTIGO2MD_OLLAMA`. Parcial em 2026-12-03: no Docker
  Desktop o container alcança um serviço que escuta só em `127.0.0.1` do Mac (research D7); falta o Ollama real e os
  demais runtimes.
- Cenário 12 do quickstart: executado em 2026-12-03 contra a stack real (Docker Desktop 29.9.2): passa.
- `ARTIGO2MD_KEYCHAIN=1 cargo test` em `desktop/src-tauri` (teste do Keychain real; pede acesso ao Keychain).

## Achados da FASE 7

- A pasta `.claude/` do repositório não está no `.gitignore` e o `.claude/enforcement-log.jsonl` (log do ferramental
  de execução, já com mais de 1 MB) guarda as chaves e tokens FICTÍCIOS de teste. Não é código nem configuração do
  app, mas **não deve entrar em commit**; sugerido ignorar `.claude/enforcement-log.jsonl` e
  `.claude/feature-00c-state/` (decisão do operador, nenhum arquivo foi alterado).
- `CLAUDE.md` (raiz) cita a constitution na versão 2.0.0, a versão vigente (conferido na linha 11 de `CLAUDE.md`; a correção já foi feita na tarefa 8.8).
- As variáveis `ARTIGO2MD_ANTHROPIC` e `ARTIGO2MD_OLLAMA` aparecem em plan e quickstart como opt-in de testes reais, mas
  esses testes não existem; o README e este relatório dizem isso. Criar os testes reais é uma decisão do operador.

## Integração com a page-provenance (feita no fechamento)

A branch `page-provenance` criou `src/artigo2md/store/migrations/0003_page_maps.sql`. Com a confirmação do operador
(2026-12-02), esta branch foi rebaseada sobre ela e a migração do assistente passou a ser `0004_assistant.sql`, com
os testes (`tests/test_store_migrations.py`), os comentários do store e os documentos da spec ajustados.

## Obrigações entregues às próximas features

**`chat-engine` (item 13)**, herdadas do plan SEC-06 e já escritas no item 13 de `docs/roadmap.md`:

- validar os argumentos de cada chamada de ferramenta contra o `input_schema` antes de executá-la (a camada nunca
  executa ferramenta e só garante que os argumentos são um objeto JSON);
- tratar os trechos recuperados como conteúdo não confiável (injeção indireta de instruções);
- limitar o número de rodadas de ferramenta por resposta;
- consumir a camada pela interface Python (`artigo2md.llm`: `generate`/`stream`, `Availability`, custo), sem montar
  chamadas HTTP próprias ao provedor.

**`desktop-chat` (item 14)**:

- tela da chave: usar `assistant_key_save`, `assistant_key_remove` e `assistant_key_status` (a chave nunca é devolvida;
  só `present`, `suffix` e `delivered`);
- tela do aviso: texto final aprovado, com a versão (`GET /v1/assistant/notice` e `PUT /v1/assistant/notice-acceptance`);
- escolha do provedor (Claude Haiku ou Ollama) por `PUT /v1/assistant/settings`; a escolha do modelo local já está em
  Configurações > Assistente local;
- exibir a disponibilidade (`GET /v1/assistant/availability`) e o custo real por mensagem, com `unknown`,
  `unavailable` e `local_zero` como estados próprios, nunca como zero.
