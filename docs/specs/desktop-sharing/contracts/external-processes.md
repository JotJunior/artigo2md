# Contracts: processos externos de desktop-sharing

Todos executados pelo núcleo Rust com `stack/exec.rs` (`ExecSpec`, ambiente saneado, saída mascarada linha a linha), com o prefixo
de `DockerEnv::compose_spec` (`desktop/src-tauri/src/stack/runtime.rs:382`):
`docker --context=<c> compose --project-directory <repo>/stack --env-file <repo>/stack/.env -f <repo>/stack/compose.yaml`
(o nome do projeto vem de `name: artigo2md`, `stack/compose.yaml:8`). Nenhum comando recebe o token do túnel por argumento nem por
variável de ambiente (FR-009): o Compose monta o arquivo indicado em `ARTIGO2MD_TUNNEL_TOKEN_FILE` (`stack/compose.yaml:197-205`).

| Comando (sufixo após o prefixo) | Uso | Fonte | Tempo-limite |
|---------------------------------|-----|-------|--------------|
| `--profile tunnel ps --all --format json` | sondagem do estado (research, Decision 2) | `docker compose ps` (https://docs.docker.com/reference/cli/docker/compose/ps/, lida em 2026-12-09: `--all`, `--format json` em JSON Lines, chaves `Service`, `State`, `Health` no exemplo) | 3 s, como `health.rs:30` (`PROBE_TIMEOUT` em `sharing/tunnel.rs:35`) |
| `--profile tunnel up --detach cloudflared` | ligar | `README.md`, seção "Gateway externo do chat" | 120 s `[PROPOSTA]` (mesmo teto do `--wait-timeout` de `stack/up.sh:338`) |
| `--profile tunnel stop cloudflared` | desligar (botão, corte, saída, parar infraestrutura) | `README.md`, idem; `stack/compose.yaml:186` | 30 s `[PROPOSTA]` |
| `--profile tunnel config` | só no teste opt-in: conferir a interpolação do caminho do arquivo (research, Decision 6) | `docker compose config` | — |

Saída: códigos diferentes de zero viram `tunnelStartFailed`/`tunnelStopFailed`; o texto do Docker vai só para o registro do app
(mascarado), nunca é a mensagem principal ao usuário (FR-035). A mensagem que o Docker dá para o arquivo ausente
(`create_host_path: false`, `stack/compose.yaml:204-205`) não foi observada: o app não depende dela, porque valida o arquivo antes
de chamar o Docker (US6 cenário 4).

## Fixture de sondagem

`desktop/src-tauri/src/sharing/fixtures/compose-ps.jsonl`: linhas reais capturadas na implementação (Compose do ambiente de
verificação, projeto isolado), com o comando, a versão do Compose e a data no cabeçalho do teste. Até a captura, os testes usam
linhas montadas com as chaves documentadas e o parser tolera chaves a mais e a menos.

**Requisitos da captura e do parser (risco R1, CHK021)**:

1. A tarefa de implementação da sondagem MUST capturar a saída real de `--profile tunnel ps --all --format json` num projeto Compose
   isolado, sem subir o perfil `tunnel`, e gravar a fixture com cabeçalho contendo o comando, a versão do Compose e a data; testes de
   estado só dependem de linhas que existam na fixture ou sejam montadas com as chaves documentadas.
2. A captura MUST registrar se o contêiner de um serviço de perfil aparece em `ps --all` com e sem `--profile tunnel`; a sondagem
   usa sempre `--profile tunnel` (research, Decision 2).
3. Linha que não seja JSON válido, ou objeto sem `Service` ou sem `State`, MUST tornar a sondagem inteira uma falha de sondagem
   (estado `problem`, motivo `probeFailed`), nunca `on` nem `off`. Saída vazia com código de saída 0 significa "nenhum contêiner" e dá
   `off`. Chaves desconhecidas são ignoradas.
4. Tempo esgotado (3 s) ou código de saída diferente de zero com o runtime `ready` também é falha de sondagem (`problem`).
