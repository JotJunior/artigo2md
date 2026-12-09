# Quickstart: desktop-sharing

**Feature**: `desktop-sharing` | **Date**: 2026-12-09

Cenários de verificação. Os marcados **[auto]** são testes automatizados sem Docker, rede nem conta Cloudflare (FR-040, SC-008):
`docker` falso em script num diretório temporário (padrão `FAKE_DOCKER` de `desktop/src-tauri/src/stack/lifecycle.rs:373`),
servidor HTTP falso (`desktop/src-tauri/src/test_http.rs`) e IPC simulado no vitest (`vi.mock("@tauri-apps/api/core")`). Os
**[stack]** rodam só com `ARTIGO2MD_STACK=1`, em projeto Compose isolado `artigo2md-it-<hex>` e **nunca** sobem o perfil `tunnel`.
Os **[manual]** são do operador, com a conta Cloudflare real; o agente não os simula.

## Pré-requisitos

- Repositório indicado em Configurações > Pasta do repositório; infraestrutura no ar pelo painel "Infraestrutura".
- Para os cenários manuais: um túnel nomeado na conta Cloudflare e o arquivo do token fora da pasta do repositório
  (guia da área "Compartilhamento", research, Decision 3).

## Cenário 1: Emitir, ver uma vez, listar e revogar (US1) [auto + manual]

1. Abrir "Compartilhamento" → "Novo token".
2. Preencher rótulo, dois projetos ativos, validade futura e teto `"5"` → Emitir.
3. **Expected**: janela única com o valor e "Copiar"; fechar sem copiar pede confirmação; ao fechar, o valor some.
4. A lista mostra o token `ativo`, sem valor, com custo `0` contra o teto.
5. Revogar → confirmar. **Expected**: estado "revogado" e "N gerações encerradas" com o número devolvido pela API.
6. Revogar de novo (segunda janela). **Expected**: sucesso sem efeito novo.
7. **Expected (busca, SC-004)**: o valor do token não aparece em `settings.json`, `stack-settings.json`, `sharing-settings.json`, no
   registro do app nem nas fixtures (teste automatizado procura o valor devolvido pelo servidor falso).

## Cenário 2: Recusas da emissão (US1 cenário 3) [auto]

1. Servidor falso responde `422 validation_failed` para `expires_at`, depois para `cost_cap_usd`.
2. **Expected**: mensagem em português citando só o campo; formulário continua preenchido; nenhum token criado na lista.

## Cenário 3: Ligar com aviso, ver estado, desligar (US2) [auto + manual]

1. Com arquivo configurado e `gateway` `running healthy` no `ps` falso → "Ligar túnel".
2. **Expected**: o aviso (pontos i, ii, iii de FR-002) aparece; "Cancelar" não chama o `docker` (o script falso registra zero
   chamadas `up`); confirmar chama `--profile tunnel up --detach cloudflared`.
3. `ps` falso passa a `cloudflared running`. **Expected**: estado "ligado (contêiner em execução)", lembrete do aviso e indicador
   textual na barra de status.
4. "Desligar túnel". **Expected**: chamada `--profile tunnel stop cloudflared`; estado "desligado".
5. [manual] Repetir com a conta real; conferir de fora (outra rede) que o endereço publicado responde com token válido e deixa de
   responder após desligar.

## Cenário 4: Condições não atendidas (US2 cenários 3 e 4, US6) [auto]

1. Gateway `unhealthy` → Ligar. **Expected**: recusa "O túnel depende do gateway no ar", zero chamadas ao `docker up`.
2. Sem `ARTIGO2MD_TUNNEL_TOKEN_FILE` → **Expected**: passo "Configurar o túnel".
3. Indicar arquivo inexistente, vazio, dentro do repositório, link simbólico e caminho com `$`. **Expected**: recusa com motivo;
   `stack/.env` inalterado byte a byte.
4. Arquivo válido → **Expected**: chave gravada no `.env`, demais linhas preservadas, modo `0600`; nenhum byte do arquivo lido
   (teste com arquivo sem permissão de leitura de conteúdo não se aplica: a verificação é `metadata` + abertura).
5. Apagar o arquivo depois → Ligar. **Expected**: recusa antes de chamar o Docker e volta ao passo de configuração.

## Cenário 5: Cortar todo acesso externo (US3) [auto + manual]

1. Túnel ligado e servidor falso de `revoke-all` devolvendo `{"revoked_tokens": 2, "cancelled_generations": 1}`.
2. Barra de status → indicador → confirmar. **Expected**: no máximo dois passos; resultado: túnel desligado, 2 tokens, 1 geração.
3. API fora do ar (porta fechada). **Expected**: túnel desligado, "tokens não revogados agora", corte não marcado completo.
4. `docker` falso falhando no `stop`. **Expected**: tokens revogados, comando manual exibido, aviso de que sem gateway alcançável
   nenhum token vale.
5. Nada ligado e `revoke-all` devolvendo zeros. **Expected**: "já não havia acesso externo", sem erro.
6. Outra operação de ciclo de vida em andamento. **Expected**: parte túnel "outra operação em andamento", revogação feita.
7. [manual] SC-003: medir o tempo do corte com a infraestrutura saudável (meta `[PROPOSTA]` de 10 s).

## Cenário 6: Registro de acessos e custo (US4) [auto]

1. Servidor falso com 150 registros (um com `outcome` `"valor_novo"` e `source` desconhecido).
2. **Expected**: páginas de 100; tradução dos 22 `outcome` conhecidos; o desconhecido aparece pelo valor original (SC-009); aviso do
   IP visível sem ação.
3. Apagar registro → aviso de IP e definitivo → confirmar. **Expected**: `DELETE` chamado; lista vazia; custo do token igual.

## Cenário 7: Conversas externas (US5) [auto]

1. `conversation_list` falso com uma conversa `gateway_token_id: null`, uma com o id de um token conhecido e uma com id sem token.
2. **Expected**: só as duas últimas com a marca "externa"; rótulo na de token conhecido; nenhum rótulo inventado na outra.
3. Filtros "só externas" e "por token". Apagar uma externa. **Expected**: aviso de devolução de orçamento antes de confirmar.

## Cenário 8: Fechar o app com o túnel ligado (FR-013) [auto + manual]

1. `exitPolicy = "ask"`, `ps` falso com `cloudflared running` → fechar a janela.
2. **Expected**: diálogo com "Desligar e sair" focado; "Cancelar" mantém o app aberto e o túnel ligado.
3. "Desligar e sair" com `stop` falhando. **Expected**: comando manual, "Tentar de novo" / "Sair assim mesmo".
4. `exitPolicy = "stopAndExit"` → fechar. **Expected**: sem pergunta; `stop` chamado; app encerra.
5. Túnel desligado → fechar. **Expected**: nenhum diálogo novo (comportamento existente).
6. "Parar infraestrutura" com túnel ligado. **Expected**: `stop cloudflared` antes do `down.sh`; ao fim, `ps` sem `cloudflared` em
   execução (SC-005).
7. [manual] Com a conta real: ligar o túnel, "Parar infraestrutura" e conferir que o `down.sh` termina sem erro de rede `edge`
   e que `docker compose -p artigo2md ps --all` não mostra `cloudflared` em execução (research, Decision 10).

## Cenário 9: Guia e primeira configuração [manual]

1. Seguir o guia da área com uma conta Cloudflare real, do zero, sem terminal (SC-001: meta `[PROPOSTA]` de 2 minutos para emitir
   e copiar um token, cronometrada pelo operador).
2. **Expected**: os nomes de menu do guia batem com o painel (research, Decision 3); a ordem "criar túnel → copiar token → indicar
   arquivo → ligar → adicionar rota `http://gateway:8000`" funciona; o `cloudflared` do contêiner lê o arquivo (permissão real do
   macOS conferida); se algo divergir, o guia é corrigido antes do merge.

## Cenário 10: Roundtrip End-to-End com a API real [stack]

1. `ARTIGO2MD_STACK=1 ARTIGO2MD_DB_TESTS=1`, projeto Compose isolado sem o perfil `tunnel`.
2. Teste Rust de integração (`desktop/src-tauri/tests/`, novo `sharing_roundtrip.rs`) chama o `api_client::gateway` contra a API
   real: emitir, listar, revogar, `revoke-all`, ler e apagar registros.
3. **Expected**: cada resposta desserializa nos tipos do `data-model.md` com os nomes de campo do contrato (snake_case), o valor do
   token só na emissão, `cancelled_generations` e `revoked_tokens` presentes; nenhum campo do contrato ausente.
4. No mesmo projeto, `--profile tunnel config` com um caminho de arquivo de teste (com espaço) confere a interpolação do bind
   (research, Decision 6), sem subir nada.
