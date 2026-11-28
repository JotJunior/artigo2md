# Security Checklist: Área de processamento no app desktop (desktop-processing)

**Purpose**: qualidade dos requisitos de segurança (100% local, IPC, conteúdo da API, gravação do zip, log)
**Created**: 2026-11-28
**Feature**: [spec.md](../spec.md)

## Fronteira de rede (Constitution I)

- [x] CHK001 - O requisito de conexão só para `127.0.0.1`, sem proxy e sem seguir redirecionamento, está definido também para as rotas de streaming? [Completude, Spec §FR-001, §FR-029; research Decision 2] {auto}
- [x] CHK002 - O webview está explicitamente proibido de abrir conexão (só o núcleo Rust fala com a API)? [Clareza, Spec §FR-001; plan §Technical Context (CSP `connect-src ipc: http://ipc.localhost`)] {auto}
- [x] CHK003 - Existe critério verificável de que nenhuma conexão sai do loopback? [Mensurabilidade, Spec §SC-008] {auto}

## Superfície IPC

- [x] CHK004 - Os comandos novos estão proibidos de receber caminho, URL, host ou porta do webview? [Completude, contracts/commands.md §Regras gerais] {auto}
- [x] CHK005 - Os argumentos têm validação definida (ids > 0, `engine` entre os cinco, até 50 ids por `get_jobs`) antes de chamar a API? [Clareza, contracts/commands.md tabela; Spec §FR-002] {auto}
- [x] CHK006 - As ações que criam job revalidam o estado no servidor em vez de confiar no estado da tela? [Cobertura, research Decision 8] {auto}
- [x] CHK007 - A capability do Tauri continua vazia (sem permissão nova de evento ou de sistema de arquivos)? [Consistência, research Decision 3; plan §Arquivos herdados (`capabilities/default.json` sem mudança)] {auto}

## Conteúdo vindo da API

- [x] CHK008 - Todo texto da API e do fluxo ao vivo é exibido como texto puro, sem interpretação HTML/Markdown? [Completude, Spec §FR-032; plan §Regras ("nunca `{@html}`")] {auto}
- [x] CHK009 - Há teto de memória para um quadro SSE e para o zip recebido? [Cobertura, plan §Limites (quadro 1 MiB; zip ≤ 528 MiB e igual ao `Content-Length`)] {auto}
- [x] CHK010 - O conteúdo do zip é proibido de ser aberto ou interpretado pelo app? [Clareza, Spec §FR-026] {auto}

## Gravação do zip

- [x] CHK011 - A gravação proíbe sobrescrever sem confirmação do diálogo nativo e deixar arquivo parcial no destino? [Completude, Spec §FR-026, §Edge Cases "Destino do zip já existente"; research Decision 13] {auto}
- [x] CHK012 - O caminho escolhido está proibido de chegar ao webview e ao log? [Clareza, research Decision 13; data-model `ExportOutcome` sem caminho] {auto}
- [x] CHK013 - O que acontece com o temporário oculto na pasta de destino se o app for encerrado à força no meio do download está definido? [Resolvido em research Decision 13; antes Gap, research Decision 13 cobre falha e interrupção tratadas, não encerramento do processo] {auto}

## Log e privacidade

- [x] CHK014 - O log está restrito a códigos, status e contagens, sem caminhos, nomes de documentos nem `message` da API? [Completude, Spec §FR-030; plan §Regras ("`AppState::logged`")] {auto}
- [x] CHK015 - As mensagens de erro ao usuário estão proibidas de expor pilha, texto técnico ou caminho interno? [Clareza, Spec §FR-004, §SC-007] {auto}

## Dependências

- [x] CHK016 - Toda dependência nova está sujeita a licença permissiva, e o plano declara nenhuma dependência nova? [Completude, Spec §FR-034; research Decision 16] {auto}
- [x] CHK017 - A ausência de autenticação na project-api local (proteção só por loopback, `Host` e `Origin`) é risco aceito para esta feature, que acrescenta ações de escrita (cancelar, reprocessar)? [Risco, Spec §Contratos "Regras gerais"; gate owasp-security dec-018 (herdado da project-api, fora do escopo)] {humano}
  - Decisão do operador (2026-11-28, repassada pela coordenadora; dec-045): risco aceito, coerente com a decisão de usuário único local sem login.

## Notes

- Items `{auto}` resolvidos com a evidência citada ou marcados `[Gap]`; items `{humano}` decididos pelo operador em 2026-11-28, com a decisão anotada em cada item.
- `[Gap]` CHK013 → tarefa no create-tasks (por exemplo, limpar temporários órfãos com o prefixo do app na pasta de destino ao iniciar a próxima exportação nela).
