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
6. Caminho não absoluto, caminho com aspas ou `#` e caminho com espaço nas pontas. **Expected**: cada um recusado com o motivo próprio
   de `TunnelConfig.status` (FR-009, US6-2); arquivo legível por grupo/outros → aviso, sem recusa.
7. Túnel ligado (`ps` falso com `cloudflared running`) → indicar outro arquivo. **Expected**: recusa "desligue o túnel antes de trocar o
   arquivo do token" (`tunnelRunning`), `stack/.env` inalterado byte a byte (US6-5).

## Cenário 5: Cortar todo acesso externo (US3) [auto + manual]

1. Túnel ligado e servidor falso de `revoke-all` devolvendo `{"revoked_tokens": 2, "cancelled_generations": 1}`.
2. Barra de status → indicador → confirmar. **Expected**: no máximo dois passos; resultado: túnel desligado, 2 tokens, 1 geração.
3. API fora do ar (porta fechada). **Expected**: túnel desligado, "tokens não revogados agora", corte não marcado completo.
4. `docker` falso falhando no `stop`. **Expected**: tokens revogados, comando manual exibido, aviso de que sem gateway alcançável
   nenhum token vale.
5. Nada ligado e `revoke-all` devolvendo zeros. **Expected**: "já não havia acesso externo", sem erro.
6. Outra operação de ciclo de vida em andamento. **Expected**: parte túnel "outra operação em andamento", revogação feita.
7. Túnel desligado (com e sem token ativo, inclusive API fora do ar): a ação "Cortar todo acesso externo" está visível no cabeçalho
   da área, em todas as abas; a barra de status não mostra o indicador (FR-014b). Do túnel ligado, indicador + confirmar = 2 passos (FR-014a).
8. Fechar a confirmação do corte com Esc, clique fora e botão de fechar. **Expected**: nada desligado nem revogado (FR-042).
9. [manual] SC-003: medir o tempo do corte com a infraestrutura saudável (meta de 10 s, confirmada pelo dono do produto, dec-032).
   Referência da tarefa 4.3.5 (só o núcleo, desligar do túnel simulado e servidor falso de `revoke-all` em `127.0.0.1`, teste
   `sharing::cut::tests::the_cut_measures_far_under_the_ten_second_goal_with_the_fake_server`): 0 a 1 ms em 3 execuções. Não substitui a
   medição real deste passo, que inclui `docker compose stop cloudflared` e a API em container.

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
5.bis. `exitPolicy = "ask"`, `ps` falso com saída ilegível → fechar. **Expected**: diálogo (`askUnconfirmed`) com os mesmos três botões e
   texto de que o estado do túnel não pôde ser confirmado; com `"stopAndExit"` tenta desligar; com `"exitWithoutStopping"` sai
   (dec-054, dec-077).
6. "Parar infraestrutura" com túnel ligado. **Expected**: `stop cloudflared` antes do `down.sh`; ao fim, `ps` sem `cloudflared` em
   execução (SC-005).
7. [manual] Com a conta real: ligar o túnel, "Parar infraestrutura" e conferir que o `down.sh` termina sem erro de rede `edge`
   e que `docker compose -p artigo2md ps --all` não mostra `cloudflared` em execução (research, Decision 10).
   **Conferência manual do operador (R3)**: o efeito do `down.sh` (que não leva o perfil `tunnel`) com o contêiner
   `cloudflared` parado ainda anexado à rede `edge` não é verificável por teste automatizado (FR-040: nenhum teste cria o
   contêiner do perfil `tunnel`). Se o `down.sh` falhar por causa da rede `edge`, a correção (por exemplo remover o contêiner
   parado depois do `stop`) só entra com fonte conferida; o teste automatizado cobre apenas o que o app executa (`stop`
   antes do `down.sh`, falha interrompe, `ps` sem `cloudflared` em execução).

## Cenário 9: Guia e primeira configuração [manual]

1. Seguir o guia da área com uma conta Cloudflare real, do zero, sem terminal (SC-001: meta de 2 minutos para emitir
   e copiar um token, confirmada pelo dono do produto em dec-032, cronometrada pelo operador).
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
5. No mesmo projeto isolado, `… config --services` com uma linha `COMPOSE_PROFILES=tunnel` num `.env` de teste (nunca o do usuário)
   confere se `cloudflared` entra nos serviços, sem subir nada (tarefa 3.5, risco R7). **Expected**: a saída observada é registrada em
   Decisão e decide se a recusa de FR-043 é implementada ou dispensada.

## Cenário 11: Estados vazios, fechar sem escolher, formatos e paginação (FR-041 a FR-044, US1-8, US4-5/6) [auto]

1. Sem token emitido, registro vazio, filtro "só externas" sem correspondência e emissão sem projeto ativo. **Expected**: os quatro
   textos de FR-041 e suas ações; no último, emissão desabilitada e zero chamadas `POST /v1/gateway/tokens`.
2. Esc, clique fora e botão de fechar em cada diálogo da feature (aviso do túnel, corte, revogar, apagar registro, apagar conversa
   externa, saída com túnel ligado, falha ao desligar na saída). **Expected**: efeito de "Cancelar": zero chamadas `up`/`stop`/`revoke`/
   `DELETE`; o fechamento suspenso da saída é liberado sem encerrar o app (FR-042).
3. Teto digitado como `5,25`, `5.25`, `1.234,5` e `0,0000001`. **Expected**: `"5.25"` enviado nos dois primeiros; os dois últimos
   recusados antes de enviar (milhar e 7 casas); validade enviada com o deslocamento do fuso local mostrado no formulário (FR-018).
4. Servidor falso com 100, 101 e 200 tokens. **Expected**: com 100 e 200 itens, "Carregar mais" continua oferecida e some após a página
   vazia, sem erro; com 101, some após a página de 1 item; itens repetidos entre páginas aparecem uma vez (dedup por `id`); o mesmo
   mecanismo no registro de acessos (FR-044).
5. Sondagem com uma linha ilegível entre linhas válidas e com objeto sem `State`. **Expected**: estado `problem` (`probeFailed`), nunca
   `on` (`contracts/external-processes.md`, "Requisitos da captura e do parser").
6. Lista do assistente com 150 conversas, 3 externas na segunda página. **Expected**: ao ativar "só externas" a interface carrega a
   segunda página (texto de andamento) e mostra as 3 (FR-029).
