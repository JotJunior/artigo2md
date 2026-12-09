# Contrato: comandos Tauri e tela mínima do app

**[VALIDADO — implementado e testado na `llm-providers`; mudanças entram pela spec da feature consumidora (CHK027, decisão do operador em 2026-12-03)]** Núcleo Rust em `desktop/src-tauri/src/assistant/`; interface Svelte em
`desktop/src/components/AssistantSettings.svelte` (seção nova de `SettingsView.svelte`) e `desktop/src/lib/
assistant.ts`. Erros seguem `AppError`/`ErrorCode` de `desktop/src-tauri/src/error.rs`, com mensagem em português.

## Comandos (Svelte → Rust)

| Comando | Entrada | Saída | Efeito |
|---------|---------|-------|--------|
| `assistant_key_save` | `{ api_key: string }` | `{ present: true, suffix }` | normaliza, recusa vazia, grava no Keychain (research D5) e entrega à API (`PUT /v1/assistant/credential`) |
| `assistant_key_remove` | — | `{ present: false }` | apaga do Keychain e chama `DELETE /v1/assistant/credential` |
| `assistant_key_status` | — | `{ present, suffix, delivered: bool }` | consulta Keychain e `GET /v1/assistant/credential` |
| `ollama_diagnose` | — | `OllamaDiagnosis` (data-model) | diagnóstico local (research D9) + sonda do container (`GET /v1/assistant/local-provider`) quando a stack está de pé |
| `ollama_guide` | — | lista de passos `{ id, title, body, copyable: string[], source_url }` | conteúdo embutido; sem rede |
| `assistant_settings_get` | — | `{ provider, remote_model, local_model, notice_accepted }` | `GET /v1/assistant/settings` (contracts/assistant-http.md); `remote_model` é campo aditivo (feature `desktop-chat`, tarefa 11.4): o valor devolvido pela API, para a barra do assistente mostrar o modelo remoto desde o carregamento |
| `assistant_ollama_port_get` | — | `{ port, default_port, editable }` | lê `ARTIGO2MD_OLLAMA_PORT` de `stack/.env` (ausente ou vazia = 11434); `editable` falso sem `stack/.env` |
| `assistant_ollama_port_set` | `{ port: integer }` | `{ port, default_port, editable }` | valida 1 a 65535 (`invalidParams` fora da faixa), recusa durante operação em andamento (`operationInProgress`) e sem `stack/.env` (`invalidStackSettings`), reescreve só a linha `ARTIGO2MD_OLLAMA_PORT`; nunca recebe host ou endereço (dec-047) |
| `assistant_local_model_set` | `{ local_model: string }` | `{ local_model }` | `PUT /v1/assistant/settings` com `local_model`; o nome tem de estar na lista diagnosticada (tarefa 1.7.4) |

`assistant_key_save` com Keychain indisponível: erro `keychainUnavailable` (código de `ErrorCode`, em camelCase como os demais; "Não foi possível guardar a chave com
segurança."), nada gravado em outro lugar (FR-003). Stack fora do ar: a chave é guardada e a entrega fica pendente
(`delivered: false`); acontece na próxima subida (research D6).

**Formato na ponte Tauri (observado na implementação)**: as saídas dos comandos chegam à interface em `snake_case`
(`local_model`, `container_reachable`, `stack_query_failed`, `source_url`); os argumentos seguem a conversão padrão do
Tauri para camelCase (`api_key` chega como `apiKey`, `local_model` como `localModel`, `container_reachable` como
`containerReachable`). `ollama_guide` aceita `state` e `container_reachable` opcionais: com `state` devolve só os
passos da situação; sem ele, todos. A interface (`desktop/src/lib/assistant.ts`) é o único módulo que chama esses
comandos.

## Regras do núcleo Rust

- A chave lida do Keychain vive em `stack::secret::Secret` (sem `Debug`/`Display`/`Serialize`) e é registrada no
  `Masker` antes de qualquer chamada HTTP.
- O token do app (`ARTIGO2MD_API_APP_TOKEN`) é gerado na primeira execução, ou acrescentado a um `stack/.env`
  existente que não o tenha, pela mesma rotina que já trata `ARTIGO2MD_DATA_DIR` em `stack/env_file.rs`.
- Reentrega: depois de cada `/health` `ok`, quando `GET /v1/assistant/availability` traz `credential_not_delivered`
  com chave no Keychain e quando o `suffix` de `GET /v1/assistant/credential` difere do da chave do Keychain (chave
  trocada por outro processo; plan, SEC-01). Sem chave no Keychain e com chave presente na API, o app chama
  `DELETE /v1/assistant/credential`.
- O diagnóstico usa `reqwest` (já dependência) só para `http://127.0.0.1:<porta>`, com a porta configurada (padrão
  11434; dec-047), sem proxy e sem redirecionamento, tempo-limite total 5 s (SC-006). Só essa porta é consultada: não há
  varredura, listagem de processos nem leitura do `launchd`. Porta sem resposta com o executável presente é
  `installed_stopped`, e o guia traz o passo `check_port` ("Conferir a porta do Ollama"). Nada é iniciado, baixado ou
  instalado (FR-019). `OllamaDiagnosis` traz `port`, a porta consultada.
- A porta do Ollama é lida e gravada em `stack/.env` pelo mesmo `env_file.rs` das portas da stack (chave opcional
  `ARTIGO2MD_OLLAMA_PORT`), validada no app (`stack/config.rs`, `stack/env_file.rs`) e na API (`api/settings.py`).
  O host é fixo e nenhum comando o aceita.

## Tela mínima (Configurações > Assistente local)

Mostra o campo "Porta do Ollama" (só a porta; validação 1 a 65535 na tela e no núcleo; aviso de que a API usa a nova
porta depois de reiniciar a infraestrutura; campo desligado, com explicação, sem `stack/.env`), o endereço consultado
(`http://127.0.0.1:<porta>`), o estado do diagnóstico, a lista de modelos com as capacidades e o passo do guia correspondente ao estado.
Endereços e comandos em campo de texto copiável. Não abre navegador. A tela de chave e de aviso e a aba "Assistente"
ficam na `desktop-chat`; esta feature entrega os comandos `assistant_key_*` que ela usará.

**Escolha do modelo local (CHK077, tarefa 1.7.4)**: a escolha do modelo local é feita nesta tela por um seletor da lista
diagnosticada, que grava `local_model` por `PUT /v1/assistant/settings` (comando `assistant_local_model_set`). A escolha
do provedor (Claude Haiku ou Ollama) fica na `desktop-chat`.

**Estados de carregamento e de falha (CHK075, tarefa 1.7.1)**: enquanto o diagnóstico roda (limite de 5 s, SC-006) a
tela mostra um indicador de carregamento e mantém os controles de cópia habilitados. Se a consulta à stack falhar ou
estourar o tempo, mostra a mensagem em português "Não foi possível consultar o assistente da stack." e não apaga o
resultado local; quando só a sonda do container falha, o resultado local (instalado, em execução, modelos) continua
visível e a linha da sonda mostra "não alcançável a partir do runtime".

**Reexecução (CHK076, tarefa 1.7.2)**: botão "Verificar de novo" refaz o diagnóstico; uma nova verificação também roda
quando a janela volta ao foco. Não há atualização por intervalo, para não gerar tráfego contínuo.

**Acessibilidade (CHK074, tarefa 1.7.3)**: todos os controles são alcançáveis por teclado, com ordem de foco previsível
(estado, lista de modelos, seletor, guia, botão "Verificar de novo"); cada controle tem rótulo para leitor de tela; a
mudança de estado é anunciada em região `aria-live="polite"`; endereços e comandos ficam em campos somente-leitura
com rótulo e botão "Copiar"; cores e contraste vêm dos tokens já existentes do app.
