# Security Checklist: Compartilhamento externo no app desktop (desktop-sharing)

**Purpose**: validar a qualidade dos requisitos de segredos, consentimento, controle de acesso e exposição de dados do acesso externo (não testa implementação).
**Created**: 2026-12-09
**Feature**: [spec.md](../spec.md) | Gate owasp-security: [plan.md](../plan.md) §Segurança

## Segredos

- [x] CHK001 - O ciclo de vida do valor do token do gateway está definido (só na resposta de emissão e na janela única, só em memória, sem disco, estado, configuração, log, relatório, erro nem fixture)? [Completude, Spec §FR-020, SC-004] {auto}
- [x] CHK002 - O token do app e a credencial interna do gateway estão proibidos de aparecer em resposta de comando, canal, log e requisição ao gateway? [Completude, Spec §FR-032, SC-004; contracts/tauri-commands.md preâmbulo] {auto}
- [x] CHK003 - O conteúdo do arquivo do token do túnel está proibido de ser lido além da verificação de não vazio, exibido, copiado, logado, passado por linha de comando ou variável de ambiente? [Completude, Spec §FR-009, SC-004] {auto}
- [x] CHK004 - A validação do caminho do arquivo é revalidada antes de cada ligar, reduzindo a troca por fora do app? [Cobertura, Spec §US6-4; Plan §Segurança] {auto}
- [x] CHK005 - Os requisitos de validação que protegem o `.env` (recusa de link simbólico, de caracteres de controle, `$`, aspas e `#`) estão na spec, e não só no plan? [Resolvido na tarefa 1.4.1: Spec §FR-009 (validação que protege o `.env`), §US6-2; quickstart cenário 4 passo 6] {auto}
- [x] CHK006 - O risco de o valor do token copiado ficar na área de transferência (o app não a limpa) está tratado como requisito, e não só como risco residual do plan? [Resolvido pelo dono do produto: risco residual aceito, não vira requisito (block-002, item 3, dec-032, 2026-12-10); Spec §FR-020, §Riscos residuais aceitos; Plan §Segurança] {humano}
- [x] CHK007 - Está especificado que o corte não invalida o token do túnel da Cloudflare e que o guia orienta a rotacioná-lo em suspeita de vazamento? Hoje só o plan e o guia citam isso. [Resolvido na tarefa 1.4.2: Spec §FR-014 (o corte não invalida o token do túnel), §FR-010 (passo "Rotate token" no guia, fonte research D3), §Riscos residuais aceitos] {auto}

## Consentimento e exposição

- [x] CHK008 - O aviso de que o operador do túnel enxerga o conteúdo trafegado é obrigatório antes de cada ligação, com confirmação explícita, e cancelar não liga nada? [Completude, Spec §FR-002; Constitution Exceção B] {auto}
- [x] CHK009 - O núcleo também recusa ligar sem a confirmação do aviso, para além da interface? [Cobertura, Spec §SC-002; Plan §Segurança; contracts/tauri-commands.md `tunnel_start`] {auto}
- [x] CHK010 - A repetição do aviso a cada ligação está validada pelo dono do produto, dado que a spec a registra como premissa do agente e não como dado de fonte? [Resolvido pelo dono do produto: repetição do aviso a cada ligação validada, deixa de ser premissa do agente (block-002, item 4, dec-032, 2026-12-10); Spec §Clarifications] {humano}
- [x] CHK011 - O túnel nunca é ligado ao abrir o app, ao iniciar a infraestrutura nem ao reabrir? [Completude, Spec §FR-003] {auto}
- [x] CHK012 - Há requisito que impeça o `cloudflared` de subir sem o aviso por outro caminho (uma linha `COMPOSE_PROFILES=tunnel` no `stack/.env` aplicada por "Iniciar infraestrutura")? Está como risco R7 a validar, sem requisito fechado. [Resolvido na tarefa 1.4.3 como requisito condicionado: Spec §FR-043 (recusa de iniciar a infraestrutura e de ligar o túnel enquanto a linha existir, se a verificação da tarefa 3.5 mostrar que o `cloudflared` entra); Plan R7; a verificação em si segue na tarefa 3.5] {auto}
- [x] CHK013 - O aviso de que o registro de acessos guarda o IP (dado pessoal de terceiros) está visível sem ação do usuário, e apagar exige confirmação e avisa que é definitivo? [Completude, Spec §FR-026, §FR-027] {auto}
- [x] CHK014 - O limite do alcance de apagar registros (registros sem token reconhecido não alcançados) está explícito? [Clareza, Spec §FR-026, §Lacunas conhecidas] {auto}
- [x] CHK015 - O app só se conecta a `127.0.0.1`, sem contatar a Cloudflare, o endereço público nem telemetria, e o endereço informado pelo usuário nunca é verificado ou acessado? [Completude, Spec §FR-031, §FR-008] {auto}

## Controle de acesso e contenção

- [x] CHK016 - A ação de corte desliga o túnel, revoga todos os tokens ativos, encerra gerações, é idempotente e nunca religa nada sozinha? [Completude, Spec §FR-014 a FR-017] {auto}
- [x] CHK017 - A confirmação do corte e da revogação avisa que a revogação não se desfaz? [Clareza, Spec §FR-014, §FR-022] {auto}
- [x] CHK018 - O requisito de "Parar infraestrutura" desligar também o túnel (o `down.sh` não derruba o `cloudflared`) tem critério mensurável? [Mensurabilidade, Spec §FR-006, SC-005] {auto}
- [x] CHK019 - A saída do app com o túnel ligado tem política definida pelo operador, com o encerramento forçado declarado como fora do tratamento e o estado real mostrado ao reabrir? [Completude, Spec §FR-013 (d), §Clarifications (block-001, Q2=A)] {auto}
- [x] CHK020 - Validade e teto de custo são obrigatórios e sem valor pré-preenchido, e o app não fixa os limites superiores no código? [Clareza, Spec §FR-018, §FR-019] {auto}
- [x] CHK021 - A ausência de limite global de tokens e de gerações simultâneas está registrada como risco aceito pelo operador da `chat-gateway`? [Assumption, Spec §Edge Cases "Muitos tokens ativos"; chat-gateway FR-018] {auto}
- [x] CHK022 - A concorrência entre operações de ciclo de vida (inclusive entre instâncias do app) está coberta? [Completude, Spec §FR-033] {auto}
- [x] CHK023 - Os riscos de o app depender de assistente disponível (clientes externos recebem recusa) e de edição de token inexistente estão explícitos? [Cobertura, Spec §FR-012, §Lacunas "Edição de token"] {auto}

## Integridade de exibição e cadeia de suprimento

- [x] CHK024 - Texto vindo do servidor ou do usuário é exibido como texto puro, sem interpretar marcação ou comando? [Completude, Spec §FR-024; Plan §Segurança] {auto}
- [x] CHK025 - O erro serializado ao interface não carrega detalhe (`detail: null`) que possa vazar segredo? [Cobertura, contracts/tauri-commands.md preâmbulo; Plan §Segurança] {auto}
- [x] CHK026 - Qualquer dependência nova exige licença permissiva conferida, e o plan declara nenhuma dependência nova? [Completude, Spec §FR-039; Plan research D13] {auto}
- [x] CHK027 - O conteúdo do guia sobre a Cloudflare exige fonte oficial registrada no plan, sem presunção de menus ou endereços? [Rastreabilidade, Spec §FR-010; Plan research D3, §Segurança "Rotate token"] {auto}
- [x] CHK028 - Os riscos residuais declarados no plan (valor do token na área de transferência, TOCTOU do bind do arquivo do token, token do túnel vazado não invalidado pelo corte, `needs_validation` F1/R7) foram aceitos pelo dono do produto? [Resolvido pelo dono do produto: riscos residuais aceitos (clipboard, TOCTOU do arquivo do token, token do túnel não invalidado pelo corte, R7 com recusa de iniciar) (block-002, item 5, dec-032, 2026-12-10); Spec §Riscos residuais aceitos; Plan §Segurança] {humano}

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Ambiguity]`/`[Conflict]`/`[Assumption]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- Destino dos gaps: `[Ambiguity]`/`[Conflict]` para `/clarify`; `[Gap]` para `/create-tasks` (tarefa "definir/especificar X"); `{humano}` antes de `/execute-task`
